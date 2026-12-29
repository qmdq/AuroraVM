package com.pxkf.qodroid.engine

/** Host scheduling and automatic cache preferences for ARM64 Windows guests. */
enum class QemuCpuPerformance(val setting: String, internal val targetPercent: Int?) {
    POWER_SAVER("power-saver", null),
    BALANCED("balanced", 90),
    HIGH("high", 80),
    EXTREME("extreme", 70);

    internal val prefersFastCores: Boolean
        get() = this == HIGH || this == EXTREME

    internal fun automaticCacheMb(availableMb: Long?, guestMb: Int, reserveMb: Long): Int {
        if (this == POWER_SAVER || availableMb == null) return 256
        // Budget the full guest allocation. JIT pages become resident as they
        // fill and compete with the host and guest for physical memory.
        val headroom = availableMb - guestMb - maxOf(768L, reserveMb)
        return when {
            this == EXTREME && headroom >= 2048 -> 1024
            prefersFastCores && headroom >= 1024 -> 512
            this == BALANCED && headroom >= 1536 -> 512
            else -> 256
        }
    }

    companion object {
        fun fromSetting(value: String): QemuCpuPerformance =
            entries.firstOrNull { it.setting == value } ?: BALANCED
    }
}
