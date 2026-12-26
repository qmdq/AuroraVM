/*
 * AuroraVM runtime parameter log: one JSON line every two seconds while the
 * VM runs, combining the engine's own counters with the host side (memory,
 * CPU, temperature, disk throughput). Files live under
 * files/diagnostics/perflog and can be exported as CSV from the Status
 * screen or through the control provider (perflog-export) for ADB.
 */
package com.pxkf.qodroid.engine

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import androidx.core.content.FileProvider
import com.pxkf.qodroid.BuildConfig
import com.pxkf.qodroid.data.repository.SettingsRepository
import com.pxkf.qodroid.util.CpuTemperatureReader
import com.pxkf.qodroid.util.HostMetrics
import com.pxkf.qodroid.util.PerformanceDiagnostics
import com.pxkf.qodroid.util.VmLoadSampler
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedWriter
import java.io.File
import java.io.FileWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import javax.inject.Inject
import javax.inject.Singleton

@Singleton
class PerfLogRecorder @Inject constructor(
    @ApplicationContext private val context: Context,
    private val engine: EngineHolder,
    private val settingsRepository: SettingsRepository,
) {
    data class State(
        val running: Boolean = false,
        val file: File? = null,
        val samples: Long = 0L,
        val bytes: Long = 0L,
        val lastError: String? = null,
    )

    /** Fixed column order of the CSV export; every JSONL key must appear here. */
    val columns: List<String> = COLUMNS

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state.asStateFlow()

    /** Set by the control provider for this process; null follows the setting. */
    @Volatile private var sessionOverride: Boolean? = null
    private var job: Job? = null
    private var writer: BufferedWriter? = null
    private var file: File? = null
    private var samples = 0L
    private var bytes = 0L
    private val loadSampler = VmLoadSampler()
    private val perfSampler = PerformanceDiagnostics()
    private var lastVmBudget = 0f
    private var lastTempC: Float? = null
    private var lastBlock: Pair<Long, Long>? = null
    private var lastBlockMs: Long? = null
    // PSS comes from smaps_rollup, which walks every VMA of the QEMU process
    // (170 ms on a 4 GB guest). Sampling it every tick cost a core's worth of
    // kernel time and cache; the number barely moves, so it is refreshed
    // rarely and the last value is repeated between refreshes.
    private var lastPssMb: Double? = null
    private var lastPssMs: Long = 0
    private val qmp by lazy { QmpClient(File(context.filesDir, "qmp.sock").absolutePath) }

    init {
        scope.launch {
            combine(engine.state, settingsRepository.perfLogAutoStart) { s, auto -> s to auto }
                .collect { (vm, auto) ->
                    // An ADB-forced run lasts through that run; once the VM is down the
                    // persisted switch is the authority again.
                    if (vm !is VmState.Running && vm !is VmState.Starting && job == null) sessionOverride = null
                    apply(want(vm, auto))
                }
        }
    }

    /** Control provider: force recording on (true) or off (false) for this process; null follows the setting again. */
    fun setSessionOverride(on: Boolean?) {
        sessionOverride = on
        scope.launch {
            apply(want(engine.state.value, settingsRepository.perfLogAutoStart.first()))
        }
    }

    private fun want(vm: VmState, auto: Boolean): Boolean =
        sessionOverride ?: (auto && (vm is VmState.Running || vm is VmState.Starting))

    @Synchronized
    private fun apply(want: Boolean) {
        if (want && job == null) start() else if (!want && job != null) stop()
    }

    private fun dir(): File = File(context.filesDir, "diagnostics/perflog").apply { mkdirs() }

    private fun open(): BufferedWriter {
        val f = File(dir(), "perf-" + STAMP.format(Date()) + ".jsonl")
        file = f
        samples = 0
        bytes = 0
        return BufferedWriter(FileWriter(f, true)).also { w ->
            w.write(metaLine())
            w.newLine()
            w.flush()
        }
    }

    private fun metaLine(): String {
        val o = JSONObject()
        o.put("meta", "auroravm-perflog")
        o.put("schema", 1)
        o.put("app_version", BuildConfig.VERSION_NAME)
        o.put("app_code", BuildConfig.VERSION_CODE)
        o.put("device", "${Build.MANUFACTURER} ${Build.MODEL}")
        o.put("android", Build.VERSION.RELEASE)
        o.put("abis", Build.SUPPORTED_ABIS.joinToString(","))
        o.put("qemu", BuildConfig.QEMU_VERSION_AARCH64)
        o.put("columns", JSONArray(COLUMNS))
        return o.toString()
    }

    private fun start() {
        try {
            writer = open()
            loadSampler.reset()
            perfSampler.reset()
            lastBlock = null
            lastBlockMs = null
            _state.value = State(running = true, file = file, samples = 0, bytes = 0)
            job = scope.launch {
                while (isActive) {
                    try {
                        write(sample())
                    } catch (e: Exception) {
                        _state.value = _state.value.copy(lastError = e.message ?: e.javaClass.simpleName)
                    }
                    delay(INTERVAL_MS)
                }
            }
        } catch (e: Exception) {
            _state.value = State(lastError = e.message ?: e.javaClass.simpleName)
        }
    }

    private fun stop() {
        job?.cancel()
        job = null
        runCatching { writer?.close() }
        writer = null
        prune()
        _state.value = _state.value.copy(running = false)
    }

    private fun write(line: JSONObject) {
        val w = writer ?: return
        val text = line.toString()
        w.write(text)
        w.newLine()
        w.flush()
        bytes += text.length + 1
        samples++
        if (bytes > ROTATE_BYTES) {
            w.close()
            writer = open()
        }
        _state.value = _state.value.copy(running = true, file = file, samples = samples, bytes = bytes)
    }

    /** Newest first; the current file is last because its name is the latest. */
    fun files(): List<File> = dir().listFiles { f -> f.name.startsWith("perf-") && f.name.endsWith(".jsonl") }
        ?.sortedBy { it.name } ?: emptyList()

    private fun prune() {
        files().dropLast(KEEP_FILES).forEach { it.delete() }
    }

    private suspend fun sample(): JSONObject {
        val vm = engine.state.value
        val pid = engine.emulatorPid()
        val stats = EngineStatsCollector.stats.value
        val s = EngineStatsCollector.lastLineMs.value
        val now = System.currentTimeMillis()
        val tempRaw = CpuTemperatureReader.readCpuTemperatureC()
        lastTempC = if (tempRaw == Float.MIN_VALUE) null else tempRaw
        val vmPct = pid?.let { loadSampler.sampleCpuPercent(it, settingsRepository.vmCpus.first()) }
        if (vmPct != null) lastVmBudget = vmPct
        val diag = perfSampler.sample(lastVmBudget, lastTempC)
        val metrics = HostMetrics.snapshot(context, File(context.filesDir, "storage.img"), engine.emulatorRssMb())
        val o = JSONObject()
        o.put("t_ms", now)
        o.put("iso", ISO.format(Date(now)))
        o.put("vm", vmLiteral(vm))
        engine.runningSinceMs?.let { o.put("uptime_s", (now - it) / 1000.0) }
        // Engine counters: the latest stats block and how old it is, so a stale
        // block (stats off, or the engine stuck) is visible in the data.
        s?.let { o.put("stats_age_s", (now - it) / 1000.0) }
        stats?.let { h ->
            h.guestMips?.let { o.put("guest_mips", it) }
            o.put("blocks_per_s", h.blocksPerSec)
            o.put("translated_per_s", h.translatedPerSec)
            o.put("slow_mem_per_s", h.slowMemPerSec)
            o.put("sysreg_per_s", h.sysregPerSec)
            o.put("irq_per_s", h.interruptsPerSec)
            o.put("exc_per_s", h.exceptionsPerSec)
            o.put("tlb_flush_per_s", h.tlbFlushPerSec)
            h.refillWalksPerSec?.let { o.put("refill_walks_per_s", it) }
            o.put("ijc_fills_per_s", h.ijcFillsPerSec)
            h.mmioTotalPerSec?.let { o.put("mmio_total_per_s", it) }
            h.slowPageEndPerSec?.let { o.put("slow_page_end_per_s", it) }
            h.slowTlbMissPerSec?.let { o.put("slow_tlb_miss_per_s", it) }
            h.slowOtherPerSec?.let { o.put("slow_other_per_s", it) }
            h.kickAllPerSec?.let { o.put("kick_all_per_s", it) }
            h.wakePerSec?.let { o.put("wakes_per_s", it) }
            h.hostRssMb?.let { o.put("host_rss_mb", it) }
            h.hostAnonHugeMb?.let { o.put("host_anon_huge_mb", it) }
            h.minorFaultsPerSec?.let { o.put("minor_faults_per_s", it) }
            h.majorFaultsPerSec?.let { o.put("major_faults_per_s", it) }
            o.put("jit_mb", h.jitMb)
            o.put("idle_pct", h.idlePercent)
            if (h.mmioRegions.isNotEmpty()) o.put("mmio_regions", JSONObject(h.mmioRegions.mapValues { it.value.first }))
        }
        // Host side.
        o.put("phone_avail_ram_mb", metrics.phoneAvailRamMb)
        o.put("phone_total_ram_mb", metrics.phoneTotalRamMb)
        metrics.loadAvg1?.let { o.put("load1", it) }
        metrics.loadAvg5?.let { o.put("load5", it) }
        diag?.let { d ->
            d.hostCpuPercent?.let { o.put("host_cpu_pct", it) }
            o.put("swap_used_mb", d.swapUsedMb)
            o.put("swap_kb_s", d.bestSwapKbPerSec)
        }
        lastTempC?.let { o.put("cpu_temp_c", it) }
        o.put("thermal_status", thermalStatus())
        batteryTempC()?.let { o.put("battery_temp_c", it) }
        vmPct?.let { o.put("vm_cpu_pct", it) }
        metrics.emulatorRssMb?.let { o.put("engine_rss_mb", it) }
        val nowMs = System.currentTimeMillis()
        if (pid != null && (lastPssMb == null || nowMs - lastPssMs >= PSS_INTERVAL_MS)) {
            HostMetrics.processPssMb(pid)?.let { lastPssMb = it }
            lastPssMs = nowMs
        }
        lastPssMb?.let { o.put("engine_pss_mb", it) }
        // Disk throughput from QMP block statistics deltas (one fresh connection per query).
        if (vm is VmState.Running) {
            runCatching { qmp.execute("query-blockstats", timeoutMs = 1_500) }.getOrNull()?.getOrNull()?.let { r ->
                val arr = r.optJSONArray("return")
                var rd = 0L
                var wr = 0L
                if (arr != null) for (i in 0 until arr.length()) {
                    val st = arr.optJSONObject(i)?.optJSONObject("stats") ?: continue
                    rd += st.optLong("rd_bytes", 0)
                    wr += st.optLong("wr_bytes", 0)
                }
                o.put("blk_rd_total_mb", rd / 1048576.0)
                o.put("blk_wr_total_mb", wr / 1048576.0)
                val prev = lastBlock
                val prevMs = lastBlockMs
                if (prev != null && prevMs != null && now > prevMs) {
                    val sec = (now - prevMs) / 1000.0
                    o.put("blk_rd_mb_s", ((rd - prev.first) / 1048576.0) / sec)
                    o.put("blk_wr_mb_s", ((wr - prev.second) / 1048576.0) / sec)
                }
                lastBlock = rd to wr
                lastBlockMs = now
            }
        }
        return o
    }

    private fun thermalStatus(): String {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return "unknown"
        val pm = context.getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return "unknown"
        return when (pm.currentThermalStatus) {
            PowerManager.THERMAL_STATUS_NONE -> "none"
            PowerManager.THERMAL_STATUS_LIGHT -> "light"
            PowerManager.THERMAL_STATUS_MODERATE -> "moderate"
            PowerManager.THERMAL_STATUS_SEVERE -> "severe"
            PowerManager.THERMAL_STATUS_CRITICAL -> "critical"
            PowerManager.THERMAL_STATUS_EMERGENCY -> "emergency"
            PowerManager.THERMAL_STATUS_SHUTDOWN -> "shutdown"
            else -> "unknown"
        }
    }

    private fun batteryTempC(): Double? {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
        val tenths = intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)
        return if (tenths == Int.MIN_VALUE) null else tenths / 10.0
    }

    private fun vmLiteral(vm: VmState): String = when (vm) {
        VmState.Idle -> "idle"
        VmState.Starting -> "starting"
        VmState.Running -> "running"
        VmState.Stopped -> "stopped"
        is VmState.Error -> "error"
    }

    /** CSV of every retained log (fixed column order, blanks for missing keys). */
    fun exportCsv(): File? {
        val logs = files()
        if (logs.isEmpty()) return null
        val out = File(context.filesDir, "diagnostics/aurora-perflog-" + STAMP.format(Date()) + ".csv")
        out.parentFile?.mkdirs()
        out.bufferedWriter().use { w ->
            w.write(COLUMNS.joinToString(","))
            w.newLine()
            for (log in logs) {
                log.forEachLine { line ->
                    if (line.isEmpty()) return@forEachLine
                    val o = runCatching { JSONObject(line) }.getOrNull() ?: return@forEachLine
                    if (o.has("meta")) return@forEachLine
                    w.write(COLUMNS.joinToString(",") { c ->
                        val v = o.opt(c)
                        when (v) {
                            null, JSONObject.NULL -> ""
                            is Number -> JSONObject.numberToString(v.toDouble())
                            is String -> "\"" + v.replace("\"", "\"\"") + "\""
                            else -> "\"" + v.toString().replace("\"", "\"\"") + "\""
                        }
                    })
                    w.newLine()
                }
            }
        }
        return out
    }

    /** Shares the CSV through the system sheet; returns false when there is nothing to export. */
    fun shareCsv(): Boolean {
        val csv = exportCsv() ?: return false
        val uri = FileProvider.getUriForFile(context, context.packageName + ".fileprovider", csv)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "text/csv"
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        val chooser = Intent.createChooser(send, csv.name).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(chooser)
        return true
    }

    companion object {
        /** PSS refresh cadence; see [lastPssMb] for why it is not every sample. */
        private const val PSS_INTERVAL_MS = 30_000L
        private const val INTERVAL_MS = 2_000L
        private const val ROTATE_BYTES = 32L * 1024 * 1024
        private const val KEEP_FILES = 10
        private val STAMP = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US)
        private val ISO = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }
        val COLUMNS: List<String> = listOf(
            "t_ms", "iso", "vm", "uptime_s", "stats_age_s",
            "guest_mips", "blocks_per_s", "translated_per_s", "slow_mem_per_s", "sysreg_per_s",
            "irq_per_s", "exc_per_s", "tlb_flush_per_s", "refill_walks_per_s", "ijc_fills_per_s",
            "mmio_total_per_s", "slow_page_end_per_s", "slow_tlb_miss_per_s", "slow_other_per_s",
            "kick_all_per_s", "wakes_per_s", "host_rss_mb", "host_anon_huge_mb",
            "minor_faults_per_s", "major_faults_per_s", "jit_mb", "idle_pct",
            "phone_avail_ram_mb", "phone_total_ram_mb", "load1", "load5", "swap_used_mb", "swap_kb_s",
            "host_cpu_pct", "cpu_temp_c", "thermal_status", "battery_temp_c", "vm_cpu_pct",
            "engine_rss_mb", "engine_pss_mb", "blk_rd_mb_s", "blk_wr_mb_s", "blk_rd_total_mb", "blk_wr_total_mb",
        )
    }
}
