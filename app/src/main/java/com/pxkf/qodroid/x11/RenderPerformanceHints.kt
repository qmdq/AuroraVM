// SPDX-License-Identifier: GPL-2.0-or-later
package com.pxkf.qodroid.x11

import android.content.Context
import android.os.Build
import android.os.PerformanceHintManager
import android.os.PowerManager
import android.os.Process
import android.util.Log
import android.annotation.TargetApi

/** ADPF session owned exclusively by the actual X11 render thread. */
internal interface RenderPerformanceHints {
    fun begin(targetNanos: Long, lowPower: Boolean): Long
    fun end(startNanos: Long)
    fun close()

    companion object {
        fun create(context: Context): RenderPerformanceHints {
            if (Build.VERSION.SDK_INT < 31) return NoHints
            return runCatching<RenderPerformanceHints> { Api31(context.applicationContext) }.getOrDefault(NoHints)
        }
    }
}

private object NoHints : RenderPerformanceHints {
    override fun begin(targetNanos: Long, lowPower: Boolean) = 0L
    override fun end(startNanos: Long) = Unit
    override fun close() = Unit
}

@TargetApi(31)
private class Api31(context: Context) : RenderPerformanceHints {
    private val manager = context.getSystemService(PerformanceHintManager::class.java)
    private val power = context.getSystemService(PowerManager::class.java)
    private var session: PerformanceHintManager.Session? = null
    private var currentTarget = 0L
    private var currentEfficiency: Boolean? = null
    private var lastPolicyCheck = 0L
    private var thermalSevere = false
    private var batterySaver = false
    private var retryAfter = 0L
    private var unavailable = manager == null

    override fun begin(targetNanos: Long, lowPower: Boolean): Long {
        if (unavailable) return 0L
        val now = System.nanoTime()
        // System thermal/power queries are not on every frame's hot path.
        if (lastPolicyCheck == 0L || now - lastPolicyCheck >= 1_000_000_000L) {
            lastPolicyCheck = now
            runCatching { power?.currentThermalStatus }.getOrNull()?.let {
                thermalSevere = it >= PowerManager.THERMAL_STATUS_SEVERE
            }
            runCatching { power?.isPowerSaveMode }.getOrNull()?.let { batterySaver = it }
        }
        val efficiency = lowPower || batterySaver
        if (thermalSevere || (efficiency && Build.VERSION.SDK_INT < 35)) {
            close()
            return 0L
        }
        if (now < retryAfter) return 0L
        // The target is the configured render interval, not a made-up guest FPS.
        // The renderer supplies the current cap (including low-power cap).
        return try {
            var active = session
            if (active == null) {
                active = manager?.createHintSession(intArrayOf(Process.myTid()), targetNanos)
                if (active == null) {
                    unavailable = true // unsupported device; normal rendering continues
                    return 0L
                }
                session = active
                currentTarget = targetNanos
                currentEfficiency = null
                Log.i("AuroraADPF", "X11 render hint session created tid=${Process.myTid()}")
            }
            if (currentTarget != targetNanos) {
                active.updateTargetWorkDuration(targetNanos)
                currentTarget = targetNanos
            }
            if (Build.VERSION.SDK_INT >= 35 && currentEfficiency != efficiency) {
                active.setPreferPowerEfficiency(efficiency)
                currentEfficiency = efficiency
            }
            System.nanoTime()
        } catch (e: RuntimeException) {
            disableTemporarily(now, e)
            0L
        }
    }

    override fun end(startNanos: Long) {
        if (startNanos == 0L) return
        val now = System.nanoTime()
        val elapsed = now - startNanos
        if (elapsed <= 0) return
        try {
            session?.reportActualWorkDuration(elapsed)
        } catch (e: RuntimeException) {
            disableTemporarily(now, e)
        }
    }

    private fun disableTemporarily(now: Long, error: RuntimeException) {
        close()
        retryAfter = now + 5_000_000_000L
        Log.d("AuroraADPF", "Performance hint unavailable; rendering normally", error)
    }

    override fun close() {
        runCatching { session?.close() }
        session = null
        currentTarget = 0L
        currentEfficiency = null
    }
}
