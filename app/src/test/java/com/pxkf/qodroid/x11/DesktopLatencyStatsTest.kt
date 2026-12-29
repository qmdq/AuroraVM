package com.pxkf.qodroid.x11

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DesktopLatencyStatsTest {
    @Test
    fun eachPhaseReportsItsOwnPercentilesAndDiscardsOldestSamples() {
        val stats = DesktopLatencyStats(capacity = 4)
        val queue = DesktopLatencyStats.Phase.INPUT_QUEUE
        val write = DesktopLatencyStats.Phase.INPUT_WRITE
        for (us in listOf(100, 1, 2, 3, 4)) stats.record(queue, us * 1000L)
        stats.record(write, 9_000)
        val snapshot = stats.drain()
        assertEquals(DesktopLatencyStats.Summary(4, 1, 2, 2, 4, 4), snapshot[queue])
        assertEquals(DesktopLatencyStats.Summary(1, 0, 9, 9, 9, 9), snapshot[write])
        assertTrue(stats.drain().isEmpty())
    }
}
