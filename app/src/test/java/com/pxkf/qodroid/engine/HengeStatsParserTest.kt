package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class HengeStatsParserTest {

    @Before
    fun reset() {
        EngineStatsCollector.reset()
    }

    private val mainLine =
        "stats   12s: blocks 1.25M/s, translated 250/s " +
            "(again: va 10.0% va+pa 2.0%; 5.0% of time, 12.5 insns, 3.2x), " +
            "slow mem 40K/s, mrs 120K/s msr 30K/s sys 8K/s, " +
            "exc 2/s irq 150/s, tlb flush 20/s, fetch walks 100K/s, " +
            "wfi 30/s (25% idle), flushes 1/s (smc 1 ic 0 full 0), " +
            "blocks held 1200 (4.5 MB, 2 full flushes), " +
            "chained 900/s ijc fills 200K/s resets 5/s, el1 pc ffff800010000000\n"

    @Test
    fun parsesMainStatsLine() {
        val snapshot = HengeStatsParser.applyLine(null, mainLine)
        assertNotNull(snapshot)
        snapshot!!
        assertEquals(12.0, snapshot.uptimeSec, 0.001)
        assertEquals(1_250_000.0, snapshot.blocksPerSec, 0.001)
        assertEquals(250.0, snapshot.translatedPerSec, 0.001)
        assertEquals(5.0, snapshot.translateTimePercent, 0.001)
        assertEquals(12.5, snapshot.avgInsnsPerTranslation, 0.001)
        assertEquals(3.2, snapshot.expansion, 0.001)
        assertEquals(40_000.0, snapshot.slowMemPerSec, 0.001)
        assertEquals(158_000.0, snapshot.sysregPerSec, 0.001)
        assertEquals(2.0, snapshot.exceptionsPerSec, 0.001)
        assertEquals(150.0, snapshot.interruptsPerSec, 0.001)
        assertEquals(20.0, snapshot.tlbFlushPerSec, 0.001)
        assertEquals(100_000.0, snapshot.fetchWalksPerSec, 0.001)
        assertEquals(30.0, snapshot.wfiPerSec, 0.001)
        assertEquals(25.0, snapshot.idlePercent, 0.001)
        assertEquals(1.0, snapshot.flushPerSec, 0.001)
        assertEquals(1.0, snapshot.smcFlushPerSec, 0.001)
        assertEquals(2L, snapshot.fullFlushTotal)
        assertEquals(1200, snapshot.blocksHeld)
        assertEquals(4.5, snapshot.jitMb, 0.001)
        assertEquals(900.0, snapshot.chainedPerSec, 0.001)
        assertEquals(200_000.0, snapshot.ijcFillsPerSec, 0.001)
        assertEquals(5.0, snapshot.ijcResetsPerSec, 0.001)
        assertEquals(1, snapshot.el)
        assertEquals("ffff800010000000", snapshot.pc)
        assertNull(snapshot.guestMips)
    }

    @Test
    fun mergesRefillAuroraWalksAndAotLines() {
        var snapshot = HengeStatsParser.applyLine(null, mainLine)
        snapshot = HengeStatsParser.applyLine(
            snapshot,
            "  refill: calls 100K/s, early-reject 20K/s, walks 30K/s (probe light)",
        )!!
        snapshot = HengeStatsParser.applyLine(
            snapshot,
            "  aurora: guest-insns 45.5M/s (block-entry estimate) cpu0 20.0M/s cpu1 25.5M/s, " +
                "indirect 12K/s, translate-wait 3K/s 1.5ms, translate 80.0 us",
        )!!
        snapshot = HengeStatsParser.applyLine(
            snapshot,
            "  walks/s by caller: refill 30.0K, ijc_resolve 10.0K, cross_addend 2.0K, " +
                "mem_slow 1.0K, other 0.5K",
        )!!
        snapshot = HengeStatsParser.applyLine(
            snapshot,
            "  aot: translations 1000, would-hit 250 (25.0%), unique 400",
        )!!

        assertEquals(100_000.0, snapshot.refillCallsPerSec!!, 0.001)
        assertEquals(20_000.0, snapshot.refillEarlyPerSec!!, 0.001)
        assertEquals(30_000.0, snapshot.refillWalksPerSec!!, 0.001)
        assertEquals(0.3, snapshot.walkRatio!!, 0.001)
        assertEquals(45_500_000.0, snapshot.guestInsnsPerSec!!, 0.001)
        assertEquals(45.5, snapshot.guestMips!!, 0.001)
        assertEquals(listOf(20_000_000.0, 25_500_000.0), snapshot.vcpuGuestInsnsPerSec)
        assertEquals(12_000.0, snapshot.indirectPerSec!!, 0.001)
        assertEquals(3_000.0, snapshot.translateWaitPerSec!!, 0.001)
        assertEquals(1.5, snapshot.translateWaitMs!!, 0.001)
        assertEquals(80.0, snapshot.translateMicros!!, 0.001)
        assertEquals(43_500.0, snapshot.walksPerSec!!, 0.001)
        assertEquals(25.0, snapshot.aotHitPercent!!, 0.001)
        assertEquals(1000L, snapshot.aotTranslationsTotal)
        assertEquals(400L, snapshot.aotUniqueTotal)
    }

    @Test
    fun newMainLineStartsAFreshInterval() {
        var snapshot = HengeStatsParser.applyLine(null, mainLine)
        snapshot = HengeStatsParser.applyLine(snapshot, "  refill: calls 9K/s, early-reject 1K/s, walks 2K/s")!!
        assertNotNull(snapshot.refillCallsPerSec)
        snapshot = HengeStatsParser.applyLine(snapshot, mainLine)!!
        assertNull(snapshot.refillCallsPerSec)
    }

    @Test
    fun collectorBuffersLinesSplitAcrossChunks() {
        EngineStatsCollector.accept(mainLine.substring(0, 40))
        assertNull(EngineStatsCollector.stats.value)
        EngineStatsCollector.accept(mainLine.substring(40))
        val snapshot = EngineStatsCollector.stats.value
        assertNotNull(snapshot)
        assertEquals(1_250_000.0, snapshot!!.blocksPerSec, 0.001)
        assertEquals(1, EngineStatsCollector.history.value.size)

        EngineStatsCollector.accept("  refill: calls 50K/s, early-reject 5K/s, wal")
        assertNull(EngineStatsCollector.stats.value!!.refillCallsPerSec)
        EngineStatsCollector.accept("ks 10K/s (probe light)\n")
        assertEquals(50_000.0, EngineStatsCollector.stats.value!!.refillCallsPerSec!!, 0.001)
    }

    @Test
    fun exportWritesJsonAndCsvWithoutInventingValues() {
        var snapshot = HengeStatsParser.applyLine(null, mainLine)!!
        snapshot = HengeStatsParser.applyLine(
            snapshot,
            "  aurora: guest-insns 45.5M/s (block-entry estimate), " +
                "indirect 12K/s, translate-wait 3K/s 1.5ms, translate 80.0 us",
        )!!
        val json = HengeStatsExport.json(listOf(snapshot))
        val csv = HengeStatsExport.csv(listOf(snapshot))
        assertTrue(json.contains("\"guest_mips\":45.500"))
        assertTrue(json.contains("\"refill_calls_per_s\":null"))
        assertTrue(csv.contains("45.500"))
        assertTrue(csv.lines().first().startsWith("uptime_s,blocks_per_s"))
    }
}
