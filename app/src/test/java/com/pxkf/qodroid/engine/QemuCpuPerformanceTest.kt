package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class QemuCpuPerformanceTest {
    @Test
    fun automaticCacheReservesGuestAndSystemMemory() {
        val extreme = QemuCpuPerformance.EXTREME
        assertEquals(256, extreme.automaticCacheMb(null, 4096, 768))
        assertEquals(256, extreme.automaticCacheMb(5500, 4096, 768))
        assertEquals(512, extreme.automaticCacheMb(6500, 4096, 768))
        assertEquals(1024, extreme.automaticCacheMb(8192, 4096, 768))
        assertEquals(256, extreme.automaticCacheMb(8192, 4096, 3400))
        assertEquals(256, QemuCpuPerformance.POWER_SAVER.automaticCacheMb(16384, 4096, 768))
        assertEquals(512, QemuCpuPerformance.HIGH.automaticCacheMb(16384, 4096, 768))
    }

    @Test
    fun tbHitPercentUsesReportedProbesOnly() {
        val base = HengeStatsSnapshot()
        assertNull(base.tbLookupHitPercent)
        val empty = HengeStatsParser.applyLine(base, "  tb-lookup: hits 0 misses 0 capacity-mib 512")!!
        assertNull(empty.tbLookupHitPercent)
        val populated = HengeStatsParser.applyLine(base, "  tb-lookup: hits 20 misses 5 capacity-mib 1024")!!
        assertEquals(1024, populated.jitCapacityMb)
        assertEquals(80.0, populated.tbLookupHitPercent!!, 0.001)
    }
}
