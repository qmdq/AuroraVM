// SPDX-License-Identifier: GPL-2.0-or-later
package com.pxkf.qodroid.engine

import java.io.File

/** Runtime evidence from QEMU's actual vCPU host threads, never launch arguments. */
enum class RuntimeAccelerator { HENGE, TCG, MIXED, UNKNOWN }

internal object RuntimeAcceleratorProbe {
    // Linux comm is limited to 15 bytes. QEMU creates "CPU <index>/Henge"
    // in henge_start_vcpu_thread and "CPU <index>/TCG" for MTTCG.
    private val vcpu = Regex("^CPU [0-9]+/(Henge|TCG)$", RegexOption.IGNORE_CASE)

    fun classify(names: Iterable<String>): RuntimeAccelerator {
        val engines = names.mapNotNull {
            val name = it.trim()
            if (name.equals("ALL CPUs/TCG", ignoreCase = true)) "tcg"
            else vcpu.matchEntire(name)?.groupValues?.get(1)?.lowercase()
        }.toSet()
        return when (engines) {
            setOf("henge") -> RuntimeAccelerator.HENGE
            setOf("tcg") -> RuntimeAccelerator.TCG
            setOf("henge", "tcg") -> RuntimeAccelerator.MIXED
            else -> RuntimeAccelerator.UNKNOWN
        }
    }

    fun read(pid: Int?): RuntimeAccelerator {
        if (pid == null || pid <= 0) return RuntimeAccelerator.UNKNOWN
        return runCatching {
            val names = File("/proc/$pid/task").listFiles()?.mapNotNull { task ->
                runCatching { File(task, "comm").readText() }.getOrNull()
            } ?: emptyList()
            classify(names)
        }.getOrDefault(RuntimeAccelerator.UNKNOWN)
    }
}
