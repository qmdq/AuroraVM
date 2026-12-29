package com.pxkf.qodroid.x11

/** Opt-in bounded samples. A full series keeps the newest observations until the next drain. */
internal class DesktopLatencyStats(private val capacity: Int = 512) {
    enum class Phase { INPUT_QUEUE, INPUT_WRITE, VNC_RECEIVE_DECODE, FRAMEBUFFER_APPLY, RENDER_QUEUE, FRAME_SUBMIT }

    data class Summary(val count: Int, val dropped: Long, val meanUs: Long,
                       val p50Us: Long, val p95Us: Long, val p99Us: Long)

    private class Series(capacity: Int) {
        val values = LongArray(capacity)
        var count = 0L
    }

    init { require(capacity > 0) }
    private val series = Array(Phase.entries.size) { Series(capacity) }

    fun record(phase: Phase, nanos: Long) {
        if (nanos < 0) return
        val row = series[phase.ordinal]
        synchronized(row) {
            row.values[(row.count % capacity).toInt()] = nanos
            row.count++
        }
    }

    fun drain(): Map<Phase, Summary> = buildMap {
        for (phase in Phase.entries) {
            val row = series[phase.ordinal]
            val (values, dropped) = synchronized(row) {
                val size = minOf(row.count, capacity.toLong()).toInt()
                val total = row.count
                row.count = 0L
                row.values.copyOf(size) to (total - size)
            }
            if (values.isEmpty()) continue
            values.sort()
            fun percentile(pct: Int) = values[((values.size * pct + 99) / 100) - 1] / 1000
            put(phase, Summary(values.size, dropped, (values.average() / 1000).toLong(),
                percentile(50), percentile(95), percentile(99)))
        }
    }
}
