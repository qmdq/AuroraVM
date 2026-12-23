/*
 * Qodroid - Rootless Podman for Android
 * Copyright (C) 2024-2026 Podroid contributors
 *
 * AuroraVM engine counters: parses the HengE `stats` block that the
 * accelerator prints to QEMU's stderr when `-accel henge,stats=N` is active.
 *
 * The engine prints one long line per interval plus a few follow-up lines
 * (refill, AOT, guest instruction estimate). Chunks arrive from the stderr
 * drain and may split a line, so [EngineStatsCollector] buffers until a
 * newline. Counters are only produced while stats are enabled; the parser
 * never guesses a missing value, and the UI shows unavailable fields as
 * unavailable rather than inventing a number.
 */
package com.pxkf.qodroid.engine

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale

/** One parsed engine interval. Rates are per second, exactly as printed. */
data class HengeStatsSnapshot(
    val uptimeSec: Double = 0.0,
    /** Dispatcher block entries per second. Direct-chained blocks bypass the
     *  dispatcher, so this is not the number of guest instructions. */
    val blocksPerSec: Double = 0.0,
    val translatedPerSec: Double = 0.0,
    val translateTimePercent: Double = 0.0,
    val avgInsnsPerTranslation: Double = 0.0,
    val expansion: Double = 0.0,
    val slowMemPerSec: Double = 0.0,
    val sysregPerSec: Double = 0.0,
    val exceptionsPerSec: Double = 0.0,
    val interruptsPerSec: Double = 0.0,
    val tlbFlushPerSec: Double = 0.0,
    val fetchWalksPerSec: Double = 0.0,
    val wfiPerSec: Double = 0.0,
    val idlePercent: Double = 0.0,
    val flushPerSec: Double = 0.0,
    val smcFlushPerSec: Double = 0.0,
    val icFlushPerSec: Double = 0.0,
    val fullFlushTotal: Long = 0L,
    val blocksHeld: Int = 0,
    val jitMb: Double = 0.0,
    val chainedPerSec: Double = 0.0,
    val ijcFillsPerSec: Double = 0.0,
    val ijcResetsPerSec: Double = 0.0,
    val el: Int = 0,
    val pc: String = "",
    // Follow-up lines; null means the engine did not report it.
    val refillCallsPerSec: Double? = null,
    val refillEarlyPerSec: Double? = null,
    val refillWalksPerSec: Double? = null,
    val guestInsnsPerSec: Double? = null,
    val vcpuGuestInsnsPerSec: List<Double> = emptyList(),
    val indirectPerSec: Double? = null,
    val translateWaitPerSec: Double? = null,
    val translateWaitMs: Double? = null,
    val translateMicros: Double? = null,
    val walksPerSec: Double? = null,
    val aotHitPercent: Double? = null,
    val aotTranslationsTotal: Long? = null,
    val aotUniqueTotal: Long? = null,
) {
    /** Guest instructions per second, estimated from block entries. */
    val guestMips: Double? get() = guestInsnsPerSec?.div(1_000_000.0)

    /** Walks per refill call: lower means the TLB/refill path is doing less work. */
    val walkRatio: Double?
        get() = refillWalksPerSec?.takeIf { it > 0 }?.div(refillCallsPerSec ?: 0.0)
            ?.takeIf { it.isFinite() }
}

object HengeStatsParser {
    private val MAIN = Regex(
        """stats\s+([0-9.]+)s: blocks ([0-9.]+)M/s, translated ([0-9.]+)/s """ +
            """.*?([0-9.]+)% of time, ([0-9.]+) insns, ([0-9.]+)x\), """ +
            """slow mem ([0-9.]+)K/s, mrs ([0-9.]+)K/s msr ([0-9.]+)K/s sys ([0-9.]+)K/s, """ +
            """exc ([0-9.]+)/s irq ([0-9.]+)/s, tlb flush ([0-9.]+)/s, """ +
            """fetch walks ([0-9.]+)K/s, wfi ([0-9.]+)/s \(([0-9.]+)% idle\), """ +
            """flushes ([0-9.]+)/s \(smc ([0-9.]+) ic ([0-9.]+) full ([0-9.]+)\), """ +
            """blocks held (\d+) \(([0-9.]+) MB, (\d+) full flushes\), """ +
            """chained ([0-9.]+)/s ijc fills ([0-9.]+)K/s resets ([0-9.]+)/s, """ +
            """el(\d+) pc ([0-9a-f]+)""",
    )
    private val REFILL = Regex(
        """refill: calls ([0-9.]+)K/s, early-reject ([0-9.]+)K/s, walks ([0-9.]+)K/s""",
    )
    private val AURORA = Regex(
        """aurora: guest-insns ([0-9.]+)M/s \(block-entry estimate\)(.*), """ +
            """indirect ([0-9.]+)K/s, translate-wait ([0-9.]+)K/s ([0-9.]+)ms, """ +
            """translate ([0-9.]+) us""",
    )
    private val AURORA_CPU = Regex("""cpu(\d+) ([0-9.]+)M/s""")
    private val WALKS = Regex(
        """walks/s by caller: refill ([0-9.]+)K, ijc_resolve ([0-9.]+)K, """ +
            """cross_addend ([0-9.]+)K, mem_slow ([0-9.]+)K, other ([0-9.]+)K""",
    )
    private val AOT = Regex(
        """aot: translations (\d+), would-hit (\d+) \(([0-9.]+)%\), unique (\d+)""",
    )

    /**
     * Applies one complete stats line to [current]. A new `stats` line starts
     * a fresh interval; the follow-up lines only enrich the interval they
     * belong to. Returns null until the first main line is seen.
     */
    fun applyLine(current: HengeStatsSnapshot?, line: String): HengeStatsSnapshot? {
        val trimmed = line.trim()
        MAIN.find(trimmed)?.let { m -> return parseMain(m) }
        val base = current ?: return null
        REFILL.find(trimmed)?.let { m ->
            return base.copy(
                refillCallsPerSec = m.groupValues[1].dbl() * 1_000.0,
                refillEarlyPerSec = m.groupValues[2].dbl() * 1_000.0,
                refillWalksPerSec = m.groupValues[3].dbl() * 1_000.0,
            )
        }
        AURORA.find(trimmed)?.let { m ->
            val cpus = AURORA_CPU.findAll(m.groupValues[2])
                .map { it.groupValues[2].dbl() * 1_000_000.0 }.toList()
            return base.copy(
                guestInsnsPerSec = m.groupValues[1].dbl() * 1_000_000.0,
                vcpuGuestInsnsPerSec = cpus,
                indirectPerSec = m.groupValues[3].dbl() * 1_000.0,
                translateWaitPerSec = m.groupValues[4].dbl() * 1_000.0,
                translateWaitMs = m.groupValues[5].dbl(),
                translateMicros = m.groupValues[6].dbl(),
            )
        }
        WALKS.find(trimmed)?.let { m ->
            return base.copy(
                walksPerSec = (1..5).sumOf { m.groupValues[it].dbl() * 1_000.0 },
            )
        }
        AOT.find(trimmed)?.let { m ->
            return base.copy(
                aotTranslationsTotal = m.groupValues[1].toLongOrNull(),
                aotHitPercent = m.groupValues[3].dbl(),
                aotUniqueTotal = m.groupValues[4].toLongOrNull(),
            )
        }
        return base
    }

    private fun parseMain(m: MatchResult): HengeStatsSnapshot {
        fun g(i: Int) = m.groupValues[i].dbl()
        return HengeStatsSnapshot(
            uptimeSec = g(1),
            blocksPerSec = g(2) * 1_000_000.0,
            translatedPerSec = g(3),
            translateTimePercent = g(4),
            avgInsnsPerTranslation = g(5),
            expansion = g(6),
            slowMemPerSec = g(7) * 1_000.0,
            sysregPerSec = (g(8) + g(9) + g(10)) * 1_000.0,
            exceptionsPerSec = g(11),
            interruptsPerSec = g(12),
            tlbFlushPerSec = g(13),
            fetchWalksPerSec = g(14) * 1_000.0,
            wfiPerSec = g(15),
            idlePercent = g(16),
            flushPerSec = g(17),
            smcFlushPerSec = g(18),
            icFlushPerSec = g(19),
            fullFlushTotal = m.groupValues[23].toLongOrNull() ?: 0L,
            blocksHeld = m.groupValues[21].toIntOrNull() ?: 0,
            jitMb = g(22),
            chainedPerSec = g(24),
            ijcFillsPerSec = g(25) * 1_000.0,
            ijcResetsPerSec = g(26),
            el = m.groupValues[27].toIntOrNull() ?: 0,
            pc = m.groupValues[28],
        )
    }

    private fun String.dbl(): Double = toDoubleOrNull() ?: 0.0
}

/**
 * Process-wide collector fed from QEMU's stderr drain. A StateFlow is safe to
 * update from the drain thread; the lock only protects the line buffer and the
 * history ring so a split chunk cannot interleave with a reset.
 */
object EngineStatsCollector {
    private const val MAX_HISTORY = 60
    private val lock = Any()
    private val buffer = StringBuilder()
    private val _stats = MutableStateFlow<HengeStatsSnapshot?>(null)
    private val _history = MutableStateFlow<List<HengeStatsSnapshot>>(emptyList())

    val stats: StateFlow<HengeStatsSnapshot?> = _stats.asStateFlow()
    val history: StateFlow<List<HengeStatsSnapshot>> = _history.asStateFlow()

    fun accept(chunk: String) {
        val lines: List<String>
        synchronized(lock) {
            buffer.append(chunk)
            val text = buffer.toString()
            val end = text.lastIndexOf('\n')
            if (end < 0) return
            lines = text.substring(0, end).lines()
            buffer.setLength(0)
            buffer.append(text.substring(end + 1))
        }
        for (line in lines) acceptLine(line.trim())
    }

    private fun acceptLine(line: String) {
        if (line.isEmpty()) return
        val looksLikeStats = line.startsWith("stats ") ||
            line.startsWith("aurora:") || line.startsWith("refill:") ||
            line.startsWith("walks/s by caller:") || line.startsWith("aot:")
        if (!looksLikeStats) return
        synchronized(lock) {
            val next = HengeStatsParser.applyLine(_stats.value, line)
            if (next != null && next !== _stats.value) {
                _stats.value = next
                if (line.startsWith("stats ")) {
                    _history.value = (_history.value + next).takeLast(MAX_HISTORY)
                }
            }
        }
    }

    fun reset() {
        synchronized(lock) {
            buffer.setLength(0)
            _stats.value = null
            _history.value = emptyList()
        }
    }
}

/** JSON and CSV export of the retained counter history; no guest data is read. */
object HengeStatsExport {
    fun json(history: List<HengeStatsSnapshot>): String = buildString {
        appendLine("{")
        appendLine("  \"schema\": 1,")
        appendLine("  \"samples\": [")
        history.forEachIndexed { index, s ->
            append("    {")
            append("\"uptime_s\":").num(s.uptimeSec).append(", ")
            append("\"blocks_per_s\":").num(s.blocksPerSec).append(", ")
            append("\"guest_mips\":").nullableNum(s.guestMips).append(", ")
            append("\"translated_per_s\":").num(s.translatedPerSec).append(", ")
            append("\"translate_time_pct\":").num(s.translateTimePercent).append(", ")
            append("\"translate_us\":").nullableNum(s.translateMicros).append(", ")
            append("\"slow_mem_per_s\":").num(s.slowMemPerSec).append(", ")
            append("\"sysreg_per_s\":").num(s.sysregPerSec).append(", ")
            append("\"irq_per_s\":").num(s.interruptsPerSec).append(", ")
            append("\"exc_per_s\":").num(s.exceptionsPerSec).append(", ")
            append("\"tlb_flush_per_s\":").num(s.tlbFlushPerSec).append(", ")
            append("\"refill_calls_per_s\":").nullableNum(s.refillCallsPerSec).append(", ")
            append("\"refill_walks_per_s\":").nullableNum(s.refillWalksPerSec).append(", ")
            append("\"blocks_held\":").append(s.blocksHeld).append(", ")
            append("\"jit_mb\":").num(s.jitMb).append(", ")
            append("\"chained_per_s\":").num(s.chainedPerSec).append(", ")
            append("\"ijc_fills_per_s\":").num(s.ijcFillsPerSec).append(", ")
            append("\"idle_pct\":").num(s.idlePercent).append(", ")
            append("\"aot_hit_pct\":").nullableNum(s.aotHitPercent)
            append("}")
            if (index != history.lastIndex) append(",")
            appendLine()
        }
        appendLine("  ]")
        appendLine("}")
    }

    fun csv(history: List<HengeStatsSnapshot>): String = buildString {
        appendLine(
            "uptime_s,blocks_per_s,guest_mips,translated_per_s,translate_time_pct," +
                "translate_us,slow_mem_per_s,sysreg_per_s,irq_per_s,exc_per_s," +
                "tlb_flush_per_s,refill_calls_per_s,refill_walks_per_s,blocks_held," +
                "jit_mb,chained_per_s,ijc_fills_per_s,idle_pct,aot_hit_pct",
        )
        for (s in history) {
            appendLine(
                listOf(
                    s.uptimeSec.fmt(), s.blocksPerSec.fmt(), s.guestMips.fmt(),
                    s.translatedPerSec.fmt(), s.translateTimePercent.fmt(),
                    s.translateMicros.fmt(), s.slowMemPerSec.fmt(), s.sysregPerSec.fmt(),
                    s.interruptsPerSec.fmt(), s.exceptionsPerSec.fmt(), s.tlbFlushPerSec.fmt(),
                    s.refillCallsPerSec.fmt(), s.refillWalksPerSec.fmt(), s.blocksHeld.toString(),
                    s.jitMb.fmt(), s.chainedPerSec.fmt(), s.ijcFillsPerSec.fmt(),
                    s.idlePercent.fmt(), s.aotHitPercent.fmt(),
                ).joinToString(","),
            )
        }
    }

    private fun StringBuilder.num(value: Double): StringBuilder =
        append(String.format(Locale.US, "%.3f", value))

    private fun StringBuilder.nullableNum(value: Double?): StringBuilder =
        if (value == null) append("null") else num(value)

    private fun Double?.fmt(): String =
        if (this == null) "" else String.format(Locale.US, "%.3f", this)
}
