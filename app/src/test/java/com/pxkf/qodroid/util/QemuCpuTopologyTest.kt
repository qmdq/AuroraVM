package com.pxkf.qodroid.util

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class QemuCpuTopologyTest {
    @Test
    fun usesAllowedCpuIdsWithoutAssumingContiguousCores() {
        assertEquals(listOf(0, 2, 3, 4, 7), QemuCpuTopology.parseCpuList("0,2-4,7"))
        assertEquals(emptyList<Int>(), QemuCpuTopology.parseCpuList("0,7-4"))
        assertEquals(emptyList<Int>(), QemuCpuTopology.parseCpuList("0,1024"))
    }

    @Test
    fun reservesTwoCoresAndKeepsLowPowerCap() {
        assertEquals(6, QemuCpuTopology.maxVcpus(8))
        assertEquals(4, QemuCpuTopology.maxVcpus(8, lowPower = true))
        assertEquals(1, QemuCpuTopology.maxVcpus(2))
    }

    @Test
    fun explicitWindowsCountCanUseAllOnlineCoresWithoutChangingRecommendation() {
        assertEquals(8, QemuCpuTopology.maxVcpus(8, reserveCores = false))
        assertEquals(4, QemuCpuTopology.maxVcpus(8, lowPower = true, reserveCores = false))
        val cores = (0..7).map { id ->
            val tier = if (id < 3) QemuCpuTopology.Tier.EFFICIENCY else QemuCpuTopology.Tier.PERFORMANCE
            QemuCpuTopology.Core(id, null, null, tier = tier)
        }
        assertEquals(5, QemuCpuTopology.recommendedVcpus(cores, (0..7).toList()))
    }

    @Test
    fun assignsVcpusInDescendingFrequencyAndLeavesSlowerCores() {
        val frequency = mapOf(0 to 2_200_000, 1 to 2_200_000, 2 to 3_100_000, 4 to 3_100_000, 7 to 3_302_400)
        val split = QemuCpuTopology.split(frequency.keys.toList(), 3) { id, metric ->
            if (metric.startsWith("cpufreq/")) frequency[id] else null
        }
        assertEquals(QemuCpuTopology.Split(listOf(7, 2, 4), listOf(0, 1), 3302), split)
    }

    @Test
    fun derivesPeakOnlyFromBoundCoresWhenUsingCapacityRanking() {
        val capacity = mapOf(0 to 100, 1 to 300, 2 to 200, 3 to 400)
        val frequency = mapOf(0 to 4_000_000, 1 to 3_000_000, 3 to 3_200_000)
        val readMetric: (Int, String) -> Int? = { id, metric ->
            if (metric == "cpu_capacity") capacity[id] else frequency[id]
        }
        assertEquals(QemuCpuTopology.Split(listOf(3, 1), listOf(2, 0), 3200),
            QemuCpuTopology.split(capacity.keys.toList(), 2, readMetric))
        assertEquals(QemuCpuTopology.Split(listOf(3), listOf(2, 0), null),
            QemuCpuTopology.split(listOf(3, 2, 0), 1) { id, metric ->
                if (metric == "cpu_capacity") capacity[id] else null
            })
    }

    @Test
    fun unknownTopologyFallsBackToDefaultScheduling() {
        assertNull(QemuCpuTopology.split(listOf(0, 1, 2), 1) { _, _ -> null })
        assertNull(QemuCpuTopology.split(listOf(0, 1), 1) { _, _ -> 1000 })
    }
}
