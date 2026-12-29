package com.pxkf.qodroid.util

import android.os.SystemClock
import android.system.Os
import android.system.OsConstants
import java.io.File

/** Measures time scheduled on the host. One fully busy host core is 100%. */
internal class QemuThreadSampler {
    data class Usage(val tid: Int, val name: String, val vcpu: Int?, val percent: Double?)
    internal data class Stat(val name: String, val cpuTicks: Long, val startTicks: Long)
    private data class Window(val pid: Int, val timeNs: Long, val stats: Map<Int, Stat>)

    private val clockHz by lazy { runCatching { Os.sysconf(OsConstants._SC_CLK_TCK) }.getOrNull() }
    private var previous: Window? = null

    fun sample(pid: Int?): List<Usage>? {
        val tickRate = clockHz?.takeIf { it > 0 }
        if (pid == null || tickRate == null) {
            previous = null
            return null
        }
        val tasks = File("/proc/$pid/task").listFiles()
        if (tasks == null) {
            previous = null
            return null
        }
        val time = SystemClock.elapsedRealtimeNanos()
        val current = tasks.mapNotNull { task ->
            val tid = task.name.toIntOrNull() ?: return@mapNotNull null
            val stat = runCatching { parseStat(File(task, "stat").readText()) }.getOrNull()
                ?: return@mapNotNull null
            tid to stat
        }.toMap()
        val last = previous?.takeIf { it.pid == pid }
        previous = Window(pid, time, current)
        if (current.isEmpty()) return null
        val elapsed = last?.let { time - it.timeNs }?.takeIf { it > 0 }
        return current.map { (tid, stat) ->
            val delta = last?.stats?.get(tid)?.takeIf { it.startTicks == stat.startTicks }
                ?.let { stat.cpuTicks - it.cpuTicks }?.takeIf { it >= 0 }
            val percent = if (delta != null && elapsed != null) {
                delta * 100_000_000_000.0 / tickRate / elapsed
            } else {
                null
            }
            Usage(tid, stat.name, vcpuName.matchEntire(stat.name)?.groupValues?.get(1)?.toIntOrNull(), percent)
        }.sortedWith(compareBy<Usage> { it.vcpu ?: Int.MAX_VALUE }.thenBy { it.tid })
    }

    companion object {
        private val whitespace = Regex("\\s+")
        private val vcpuName = Regex("CPU (\\d+)/(?:Henge|TCG)")

        internal fun parseStat(line: String): Stat? {
            val opening = line.indexOf('(')
            val closing = line.lastIndexOf(')')
            if (opening < 0 || closing <= opening) return null
            val fields = line.substring(closing + 1).trim().split(whitespace)
            val user = fields.getOrNull(11)?.toLongOrNull() ?: return null
            val system = fields.getOrNull(12)?.toLongOrNull() ?: return null
            val start = fields.getOrNull(19)?.toLongOrNull() ?: return null
            return Stat(line.substring(opening + 1, closing), user + system, start)
        }
    }
}
