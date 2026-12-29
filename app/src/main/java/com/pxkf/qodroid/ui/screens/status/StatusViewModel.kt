package com.pxkf.qodroid.ui.screens.status

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import androidx.core.content.FileProvider
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.pxkf.qodroid.data.repository.PortForwardRepository
import com.pxkf.qodroid.data.repository.SettingsRepository
import com.pxkf.qodroid.engine.EngineStatsCollector
import com.pxkf.qodroid.engine.EngineHolder
import com.pxkf.qodroid.engine.EngineSelection
import com.pxkf.qodroid.engine.HengeStatsExport
import com.pxkf.qodroid.engine.HengeStatsSnapshot
import com.pxkf.qodroid.engine.PerfLogRecorder
import com.pxkf.qodroid.engine.RuntimeAccelerator
import com.pxkf.qodroid.engine.RuntimeAcceleratorProbe
import com.pxkf.qodroid.engine.VmState
import com.pxkf.qodroid.util.Bottleneck
import com.pxkf.qodroid.util.CpuTemperatureReader
import com.pxkf.qodroid.util.DiagnosticsSample
import com.pxkf.qodroid.util.HostMetrics
import com.pxkf.qodroid.util.HostMetricsSnapshot
import com.pxkf.qodroid.util.NetworkUtils
import com.pxkf.qodroid.util.PerformanceDiagnostics
import com.pxkf.qodroid.util.QemuCpuTopology
import com.pxkf.qodroid.util.QemuThreadSampler
import com.pxkf.qodroid.util.UptimeFormatter
import com.pxkf.qodroid.util.VmLoadSampler
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import javax.inject.Inject

data class StatusUiState(
    val vmState: VmState = VmState.Idle,
    val backendId: String = "qemu",
    val engineSelection: EngineSelection = EngineSelection.AUTO,
    val runtimeAccelerator: RuntimeAccelerator = RuntimeAccelerator.UNKNOWN,
    val uptimeLabel: String? = null,
    val phoneIp: String = "—",
    /** Every reachable IPv4 address, so a peer on a tether or second network is not left guessing. */
    val phoneAddresses: List<NetworkUtils.LocalAddress> = emptyList(),
    val vmRamMb: Int = 512,
    val vmCpus: Int = 2,
    val storageSizeGb: Int = 8,
    val windowsImageName: String? = null,
    val bandwidthMbps: Int = 0,
    val loadBalanceEnabled: Boolean = false,
    val portForwardCount: Int = 0,
    val vmLoadPercent: Float? = null,
    val vmLoadHistory: List<Float> = emptyList(),
    val vmLoadGraphUnavailable: String? = null,
    val hostCpuPercent: Float? = null,
    val swapInKbPerSec: Long? = null,
    val swapOutKbPerSec: Long? = null,
    /** Net swap movement derived from /proc/meminfo; works where vmstat is blocked. */
    val swapNetKbPerSec: Long = 0L,
    val swapUsedMb: Long = 0L,
    val swapTotalMb: Long = 0L,
    val cpuTempC: Float? = null,
    val bottleneck: Bottleneck = Bottleneck.NONE,
    /** True once the first diagnostics delta landed (2s after the screen opens). */
    val diagnosticsReady: Boolean = false,
    /** HengE counter interval in seconds; 0 means the engine counters are off. */
    val hengeStatsInterval: Int = 0,
    /** Runtime parameter log switch (persisted): record while the VM runs. */
    val perfLogAutoStart: Boolean = true,
    val metrics: HostMetricsSnapshot = HostMetricsSnapshot(
        phoneTotalRamMb = 0,
        phoneAvailRamMb = 0,
        phoneCpuCores = 1,
        loadAvg1 = null,
        loadAvg5 = null,
        loadAvg15 = null,
        phoneStorageTotalGb = 0.0,
        phoneStorageAvailGb = 0.0,
        vmDiskImageBytes = 0L,
        emulatorRssMb = null,
    ),
)

@HiltViewModel
class StatusViewModel @Inject constructor(
    @ApplicationContext private val context: Context,
    private val engine: EngineHolder,
    private val settingsRepository: SettingsRepository,
    private val portForwardRepository: PortForwardRepository,
    private val perfLogRecorder: PerfLogRecorder,
) : ViewModel() {

    private val _metrics = MutableStateFlow(defaultMetrics())
    private val _uptimeTick = MutableStateFlow(0L)
    private val _vmLoadPercent = MutableStateFlow<Float?>(null)
    private val _vmLoadHistory = MutableStateFlow<List<Float>>(emptyList())
    private val _vmLoadUnavailable = MutableStateFlow<String?>(null)
    private val _diagnostics = MutableStateFlow<DiagnosticsSample?>(null)
    private val _cpuTempC = MutableStateFlow<Float?>(null)
    private val _runtimeAccelerator = MutableStateFlow(RuntimeAccelerator.UNKNOWN)
    internal data class CpuDetails(
        val cores: List<QemuCpuTopology.Core> = emptyList(),
        val threads: List<QemuThreadSampler.Usage>? = null,
        val thermalStatus: Int? = null,
        val recommendedVcpus: Int? = null,
    )

    internal val cpuDetails = flow {
        val sampler = QemuThreadSampler()
        val power = context.getSystemService(PowerManager::class.java)
        while (true) {
            val cores = QemuCpuTopology.sample()
            val thermal = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                runCatching { power?.currentThermalStatus }.getOrNull()
            } else {
                null
            }
            emit(CpuDetails(
                cores,
                sampler.sample(engine.emulatorPid().takeIf { engine.backendIdFlow.value == "qemu" }),
                thermal,
                QemuCpuTopology.recommendedVcpus(cores, QemuCpuTopology.availableCores()),
            ))
            delay(2_000)
        }
    }.flowOn(Dispatchers.IO).stateIn(viewModelScope, SharingStarted.WhileSubscribed(), CpuDetails())

    private val loadSampler = VmLoadSampler()
    private val perfSampler = PerformanceDiagnostics()
    /** Latest VM CPU share of its own vCPU budget, fed into the diagnostics sampler. */
    private var lastVmBudgetPercent = 0f
    /** Live engine counters, fed from QEMU's stderr drain. */
    val hengeStats: StateFlow<HengeStatsSnapshot?> = EngineStatsCollector.stats
    val hengeStatsHistory: StateFlow<List<HengeStatsSnapshot>> = EngineStatsCollector.history
    /** Runtime parameter log (engine counters + host memory/CPU/temperature/disk throughput). */
    val perfLog: StateFlow<PerfLogRecorder.State> = perfLogRecorder.state
    private val _exportError = MutableStateFlow<String?>(null)
    val exportError: StateFlow<String?> = _exportError.asStateFlow()

    val uiState: StateFlow<StatusUiState> = combine(
        combine(
            engine.state,
            settingsRepository.vmRamMb,
            settingsRepository.vmCpus,
            settingsRepository.storageSizeGb,
            settingsRepository.bandwidthMbps,
        ) { vmState, ram, cpus, storage, bandwidth ->
            arrayOf(vmState, ram, cpus, storage, bandwidth)
        },
        combine(
            settingsRepository.loadBalanceEnabled,
            settingsRepository.engineSelection,
            portForwardRepository.rules,
            _metrics,
            _uptimeTick,
        ) { loadBal, engineSel, rules, metrics, tick ->
            arrayOf(loadBal, engineSel, rules, metrics, tick)
        },
        combine(
            _vmLoadPercent,
            _vmLoadHistory,
            _vmLoadUnavailable,
        ) { pct, history, unavailable ->
            arrayOf(pct, history, unavailable)
        },
        combine(
            _diagnostics,
            _cpuTempC,
            _runtimeAccelerator,
            settingsRepository.hengeStatsInterval,
            combine(settingsRepository.vmMode, settingsRepository.customImagePath, settingsRepository.perfLogAutoStart) { mode, path, auto ->
                (if (mode == com.pxkf.qodroid.engine.VmMode.WINDOWS) File(path.trim()).name else null) to auto
            },
        ) { diag, temp, accelerator, statsInterval, imageAndLog ->
            arrayOf(diag, temp, accelerator, statsInterval, imageAndLog)
        },
        engine.backendIdFlow,
    ) { a, b, c, d, backendId ->
        val vmState = a[0] as VmState
        val tick = b[4] as Long
        // NetworkUtils enumerates NetworkInterface, which is blocking I/O; keep
        // it off the main thread that this combine transform otherwise runs on.
        val (phoneIp, phoneAddresses) = withContext(Dispatchers.IO) {
            NetworkUtils.localIpv4(context) to NetworkUtils.allLocalIpv4(context)
        }
        val diag = d[0] as DiagnosticsSample?
        StatusUiState(
            vmState = vmState,
            backendId = backendId,
            engineSelection = b[1] as EngineSelection,
            runtimeAccelerator = if (backendId == "qemu" &&
                (vmState is VmState.Running || vmState is VmState.Starting))
                d[2] as RuntimeAccelerator else RuntimeAccelerator.UNKNOWN,
            uptimeLabel = uptimeLabel(vmState, tick),
            phoneIp = phoneIp,
            phoneAddresses = phoneAddresses,
            vmRamMb = a[1] as Int,
            vmCpus = a[2] as Int,
            storageSizeGb = a[3] as Int,
            windowsImageName = (d[4] as Pair<*, *>).first as String?,
            perfLogAutoStart = (d[4] as Pair<*, *>).second as Boolean,
            bandwidthMbps = a[4] as Int,
            loadBalanceEnabled = b[0] as Boolean,
            portForwardCount = (b[2] as List<*>).size,
            vmLoadPercent = c[0] as Float?,
            vmLoadHistory = c[1] as List<Float>,
            vmLoadGraphUnavailable = c[2] as String?,
            hostCpuPercent = diag?.hostCpuPercent,
            swapInKbPerSec = diag?.swapInKbPerSec,
            swapOutKbPerSec = diag?.swapOutKbPerSec,
            swapNetKbPerSec = diag?.swapNetKbPerSec ?: 0L,
            swapUsedMb = diag?.swapUsedMb ?: 0L,
            swapTotalMb = diag?.swapTotalMb ?: 0L,
            cpuTempC = d[1] as Float?,
            bottleneck = PerformanceDiagnostics.classify(diag),
            diagnosticsReady = diag != null,
            hengeStatsInterval = d[3] as Int,
            metrics = b[3] as HostMetricsSnapshot,
        )
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), StatusUiState())

    init {
        refreshMetrics()
        viewModelScope.launch {
            while (isActive) {
                delay(2_000)
                withContext(Dispatchers.IO) {
                    refreshMetrics()
                    readCpuTemperature()
                    _runtimeAccelerator.value = RuntimeAcceleratorProbe.read(engine.emulatorPid())
                    sampleVmLoad()
                    sampleDiagnostics()
                }
                if (engine.state.value is VmState.Running) {
                    _uptimeTick.value = System.currentTimeMillis()
                }
            }
        }
    }

    fun refreshMetrics() {
        val storageImg = File(context.filesDir, "storage.img")
        val rss = if (engine.state.value is VmState.Running) engine.emulatorRssMb() else null
        _metrics.value = HostMetrics.snapshot(context, storageImg, rss)
    }

    fun setHengeStatsInterval(seconds: Int) {
        viewModelScope.launch { settingsRepository.setHengeStatsInterval(seconds.coerceIn(0, 60)) }
    }

    fun clearExportError() {
        _exportError.value = null
    }

    fun setPerfLogAutoStart(on: Boolean) {
        viewModelScope.launch {
            // The UI switch is the authority: drop any perflog-start/stop override ADB left behind.
            perfLogRecorder.setSessionOverride(null)
            settingsRepository.setPerfLogAutoStart(on)
            enableCountersForLog(on)
        }
    }

    /** The engine only emits its counters with a non-zero interval; without them the
     *  log has no guest MIPS, slow-path or MMIO columns. Applies after the VM restarts. */
    private suspend fun enableCountersForLog(on: Boolean) {
        if (on && settingsRepository.hengeStatsInterval.first() == 0) {
            settingsRepository.setHengeStatsInterval(1)
        }
    }

    /** Writes one CSV of every retained runtime log and offers it. */
    fun exportPerfLog(context: Context) {
        viewModelScope.launch(Dispatchers.IO) {
            if (!perfLogRecorder.shareCsv()) {
                _exportError.value = context.getString(com.pxkf.qodroid.R.string.status_perflog_export_empty)
            }
        }
    }

    /** Writes JSON + CSV of the retained counters into filesDir and offers them. */
    fun exportStats(context: Context) {
        viewModelScope.launch(Dispatchers.IO) {
            try {
                val history = EngineStatsCollector.history.value
                if (history.isEmpty()) {
                    _exportError.value = context.getString(com.pxkf.qodroid.R.string.status_engine_export_empty)
                    return@launch
                }
                val dir = File(context.filesDir, "diagnostics").apply { mkdirs() }
                val base = "aurora-perf-" +
                    SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
                val json = File(dir, "$base.json").apply { writeText(HengeStatsExport.json(history)) }
                val csv = File(dir, "$base.csv").apply { writeText(HengeStatsExport.csv(history)) }
                val authority = context.packageName + ".fileprovider"
                val streams = arrayListOf(
                    FileProvider.getUriForFile(context, authority, json),
                    FileProvider.getUriForFile(context, authority, csv),
                )
                val send = Intent(Intent.ACTION_SEND_MULTIPLE).apply {
                    type = "text/plain"
                    putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList(streams))
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                val chooser = Intent.createChooser(
                    send,
                    context.getString(com.pxkf.qodroid.R.string.status_engine_export_chooser),
                ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(chooser)
            } catch (e: Exception) {
                _exportError.value = context.getString(
                    com.pxkf.qodroid.R.string.status_engine_export_failed,
                    e.message ?: e.javaClass.simpleName,
                )
            }
        }
    }

    private fun sampleVmLoad() {
        if (engine.state.value !is VmState.Running) {
            loadSampler.reset()
            lastVmBudgetPercent = 0f
            _vmLoadPercent.value = null
            _vmLoadHistory.value = emptyList()
            _vmLoadUnavailable.value = null
            return
        }

        val pid = engine.emulatorPid()
        if (pid == null) {
            loadSampler.reset()
            lastVmBudgetPercent = 0f
            _vmLoadPercent.value = null
            _vmLoadHistory.value = emptyList()
            _vmLoadUnavailable.value = "avf"
            return
        }

        _vmLoadUnavailable.value = null
        val pct = loadSampler.sampleCpuPercent(pid, uiState.value.vmCpus) ?: return
        lastVmBudgetPercent = pct
        _vmLoadPercent.value = pct
        _vmLoadHistory.value = (_vmLoadHistory.value + pct).takeLast(VmLoadSampler.MAX_SAMPLES)
    }

    /**
     * Feeds the VM's CPU share of its own budget (from [sampleVmLoad]) into the
     * host sampler, so the diagnosis can tell "the phone is saturated" apart
     * from "the guest wants more vCPUs".
     *
     * A null sample (warm-up, or /proc unreadable on a locked-down OEM) simply
     * leaves the last value in place; the UI shows whichever per-field signals
     * survived rather than consulting a single "unavailable" flag.
     */
    private fun sampleDiagnostics() {
        val sample = perfSampler.sample(lastVmBudgetPercent, _cpuTempC.value) ?: return
        _diagnostics.value = sample
    }

    private fun readCpuTemperature() {
        val raw = CpuTemperatureReader.readCpuTemperatureC()
        _cpuTempC.value = if (raw == Float.MIN_VALUE) null else raw
    }

    private fun defaultMetrics(): HostMetricsSnapshot {
        val storageImg = File(context.filesDir, "storage.img")
        return HostMetrics.snapshot(context, storageImg, null)
    }

    private fun uptimeLabel(vmState: VmState, tick: Long): String? {
        if (vmState !is VmState.Running) return null
        val since = engine.runningSinceMs ?: return null
        val secs = ((tick.takeIf { it > 0 } ?: System.currentTimeMillis()) - since) / 1000
        if (secs < 0) return null
        return UptimeFormatter.format(context, secs)
    }
}
