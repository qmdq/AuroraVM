/*
 * Qodroid - Rootless Podman for Android
 * Copyright (C) 2024-2026 Podroid contributors
 *
 * Host-side resource snapshots for the Status screen.
 */
package com.pxkf.qodroid.util

import android.app.ActivityManager
import android.content.Context
import android.os.StatFs
import android.system.Os
import android.system.OsConstants
import java.io.File
import kotlin.math.roundToInt

data class HostMetricsSnapshot(
    val phoneTotalRamMb: Long,
    val phoneAvailRamMb: Long,
    val phoneCpuCores: Int,
    val loadAvg1: Float?,
    val loadAvg5: Float?,
    val loadAvg15: Float?,
    val phoneStorageTotalGb: Double,
    val phoneStorageAvailGb: Double,
    val vmDiskImageBytes: Long,
    val emulatorRssMb: Long?,
)

object HostMetrics {
    fun snapshot(
        context: Context,
        storageImg: File,
        emulatorRssMb: Long?,
    ): HostMetricsSnapshot {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mem = ActivityManager.MemoryInfo()
        am.getMemoryInfo(mem)

        val stat = StatFs(context.filesDir.absolutePath)
        val load = readLoadAvg()

        return HostMetricsSnapshot(
            phoneTotalRamMb = mem.totalMem / (1024 * 1024),
            phoneAvailRamMb = mem.availMem / (1024 * 1024),
            phoneCpuCores = DeviceResourcePolicy.deviceCpuCount(),
            loadAvg1 = load?.first,
            loadAvg5 = load?.second,
            loadAvg15 = load?.third,
            phoneStorageTotalGb = stat.totalBytes / (1024.0 * 1024 * 1024),
            phoneStorageAvailGb = stat.availableBytes / (1024.0 * 1024 * 1024),
            vmDiskImageBytes = if (storageImg.isFile) diskFootprintBytes(storageImg) else 0L,
            emulatorRssMb = emulatorRssMb,
        )
    }

    fun readLoadAvg(): Triple<Float, Float, Float>? = try {
        val parts = File("/proc/loadavg").readText().trim().split(Regex("\\s+"))
        if (parts.size < 3) null
        else Triple(parts[0].toFloat(), parts[1].toFloat(), parts[2].toFloat())
    } catch (_: Exception) {
        null
    }

    /**
     * Real on-disk footprint of a possibly sparse file: st_blocks * 512.
     * storage.img is created sparse via RandomAccessFile.setLength(), so
     * File.length() reports the full apparent capacity (a permanently 100%-full
     * bar); the allocated block count reflects how much the VM disk actually
     * occupies on the phone. Falls back to the apparent length if stat fails.
     */
    fun diskFootprintBytes(file: File): Long = try {
        Os.stat(file.absolutePath).st_blocks * 512L
    } catch (_: Exception) {
        file.length()
    }

    fun processPid(process: Process): Int? = try {
        val m = Process::class.java.getMethod("pid")
        (m.invoke(process) as Int).takeIf { it > 0 }
    } catch (_: Exception) {
        null
    }

    /**
     * Current resident set from /proc/[pid]/statm, in megabytes. statm reads
     * the mm counters and is O(1); /proc/[pid]/status iterates the threads
     * (23 ms on a 64-thread QEMU under load) and smaps_rollup walks every VMA
     * (170 ms on a 4 GB guest).
     */
    fun processRssMb(pid: Int): Long? = try {
        val residentPages = File("/proc/$pid/statm").useLines { lines ->
            lines.firstOrNull()?.split(' ')?.getOrNull(1)?.toLongOrNull()
        } ?: return null
        (residentPages * Os.sysconf(OsConstants._SC_PAGESIZE) / (1024.0 * 1024.0)).roundToInt().toLong()
    } catch (_: Exception) {
        null
    }

    /** VmRSS from /proc/[pid]/status, in megabytes. Prefer [processRssMb] on hot paths. */
    fun processVmRssMb(pid: Int): Long? {
        val kb = try {
            File("/proc/$pid/status").useLines { lines ->
                lines.firstOrNull { it.startsWith("VmRSS:") }
                    ?.substringAfter("VmRSS:")
                    ?.trim()
                    ?.substringBefore(" ")
                    ?.toLongOrNull()
            }
        } catch (_: Exception) {
            null
        } ?: return null
        return (kb / 1024.0).roundToInt().toLong()
    }

    /**
     * Proportional set size of a process of our own uid, from smaps_rollup
     * (Android 8.1+). Expensive: the kernel walks every VMA of the target, about
     * 170 ms for the QEMU process with a 4 GB guest, so callers sample it at a
     * slow cadence and never on a path that touches the guest.
     */
    fun processPssMb(pid: Int): Double? = try {
        File("/proc/$pid/smaps_rollup").useLines { lines ->
            lines.firstOrNull { it.startsWith("Pss:") }
                ?.substringAfter("Pss:")?.trim()?.substringBefore(" ")?.toDoubleOrNull()
        }?.div(1024.0)
    } catch (_: Exception) {
        null
    }

    fun formatGb(bytes: Long): String {
        val gb = bytes / (1024.0 * 1024 * 1024)
        return if (gb >= 10) "${gb.roundToInt()} GB" else String.format("%.1f GB", gb)
    }

    fun formatGb(gb: Double): String =
        if (gb >= 10) "${gb.roundToInt()} GB" else String.format("%.1f GB", gb)

    /**
     * Formats a megabyte value for the status rows. Whole gigabytes stay
     * unitless ("4 GB"); anything with a fractional GB keeps one decimal
     * ("14.7 GB") so the truncation that used to read a 14.7 GB phone as
     * "14 GB" is gone. Sub-gigabyte values stay in MB.
     */
    fun formatMb(mb: Long): String =
        if (mb >= 1024) {
            val whole = mb / 1024
            val tenth = mb % 1024 * 10 / 1024
            if (tenth == 0L) "$whole GB" else "$whole.$tenth GB"
        } else "$mb MB"

    fun percent(used: Long, total: Long): Float =
        if (total <= 0) 0f else (used.toFloat() / total.toFloat()).coerceIn(0f, 1f)

    fun percent(used: Double, total: Double): Float =
        if (total <= 0.0) 0f else (used / total).toFloat().coerceIn(0f, 1f)
}
