package com.pxkf.qodroid.util

import java.io.File

internal object QemuCpuTopology {
    private const val RESERVED_CORES = 2
    private const val LOW_POWER_MAX = 4
    private val cpuRange = Regex("""(\d+)(?:-(\d+))?""")
    private val cpuRoot = File("/sys/devices/system/cpu")

    data class Split(val vcpus: List<Int>, val auxiliary: List<Int>, val peakMhz: Int?)

    enum class Tier { PRIME, PERFORMANCE, EFFICIENCY }

    data class Core(
        val id: Int,
        val maxKhz: Int?,
        val capacity: Int?,
        val actualKhz: Int? = null,
        val policyKhz: Int? = null,
        val tier: Tier? = null,
    )

    fun sample(): List<Core> {
        val online = read(File(cpuRoot, "online"))?.let(::parseCpuList).orEmpty()
        val ids = online.ifEmpty { availableCores() }
        val cores = ids.map { id ->
            Core(
                id,
                metric(id, "cpufreq/cpuinfo_max_freq"),
                metric(id, "cpu_capacity"),
                metric(id, "cpufreq/cpuinfo_cur_freq"),
                metric(id, "cpufreq/scaling_cur_freq"),
            )
        }
        val ranks = coreRanks(cores)
        val levels = ranks.distinct().sorted()
        if (levels.size < 2) return cores
        return cores.zip(ranks) { core, rank ->
            core.copy(tier = when {
                rank == levels.first() -> Tier.EFFICIENCY
                rank == levels.last() && levels.size >= 3 -> Tier.PRIME
                else -> Tier.PERFORMANCE
            })
        }
    }

    private fun coreRanks(cores: List<Core>): List<Pair<Int, Int>> = when {
        cores.all { it.capacity != null } -> cores.map { checkNotNull(it.capacity) to (it.maxKhz ?: 0) }
        cores.all { it.maxKhz != null } -> cores.map { 0 to checkNotNull(it.maxKhz) }
        else -> emptyList()
    }

    private fun List<Pair<Int, Int>>.sorted() =
        sortedWith(compareBy<Pair<Int, Int>> { it.first }.thenBy { it.second })

    fun recommendedVcpus(cores: List<Core>, allowed: List<Int>): Int? {
        val eligible = cores.filter { it.id in allowed }
        if (eligible.isEmpty()) return null
        val fastCount = eligible.count { it.tier == Tier.PRIME || it.tier == Tier.PERFORMANCE }
        return minOf(maxVcpus(eligible.size), fastCount.takeIf { it > 0 } ?: eligible.size)
    }

    private fun metric(id: Int, name: String): Int? =
        read(File(cpuRoot, "cpu$id/$name"))?.toIntOrNull()?.takeIf { it > 0 }


    fun availableCores(): List<Int> {
        val allowed = runCatching {
            File("/proc/thread-self/status").useLines { lines ->
                lines.firstOrNull { it.startsWith("Cpus_allowed_list:") }
                    ?.substringAfter(':')
                    ?.trim()
            }
        }.getOrNull()?.let(::parseCpuList).orEmpty()
        val online = read(File(cpuRoot, "online"))?.let(::parseCpuList).orEmpty()
        return allowed.filter { online.isEmpty() || it in online }
    }

    fun maxVcpus(available: Int, lowPower: Boolean = false, reserveCores: Boolean = true): Int {
        val reserved = if (reserveCores || lowPower) RESERVED_CORES else 0
        val max = (available - reserved).coerceAtLeast(1)
        return if (lowPower) minOf(max, LOW_POWER_MAX) else max
    }

    fun deviceMaxVcpus(
        lowPower: Boolean = false,
        available: List<Int> = availableCores(),
        reserveCores: Boolean = true,
    ): Int = maxVcpus(
        available.size.takeIf { it > 0 } ?: DeviceResourcePolicy.deviceCpuCount(),
        lowPower,
        reserveCores,
    )

    fun split(available: List<Int>, vcpus: Int): Split? = split(available, vcpus, ::metric)

    internal fun split(available: List<Int>, vcpus: Int, readMetric: (Int, String) -> Int?): Split? {
        if (vcpus < 1 || available.size - vcpus < RESERVED_CORES) return null
        val cores = available.map { id ->
            Core(id, readMetric(id, "cpufreq/cpuinfo_max_freq"), readMetric(id, "cpu_capacity"))
        }
        val compare = when {
            cores.all { it.maxKhz != null } ->
                compareByDescending<Core> { it.maxKhz }.thenByDescending { it.capacity }
            cores.all { it.capacity != null } -> compareByDescending<Core> { it.capacity }
            else -> return null
        }
        val ordered = cores.sortedWith(compare.thenBy { it.id })
        val bound = ordered.take(vcpus)
        // SMBIOS has one speed per processor package. Describe the fastest
        // bound core only if the frequency of every bound core is known.
        val peakMhz = if (bound.all { it.maxKhz != null }) {
            bound.maxOf { checkNotNull(it.maxKhz) }.div(1000).takeIf { it in 1..0xffff }
        } else {
            null
        }
        return Split(bound.map { it.id }, ordered.drop(vcpus).map { it.id }, peakMhz)
    }

    internal fun parseCpuList(value: String): List<Int> {
        return value.split(',').flatMap { part ->
            val match = cpuRange.matchEntire(part) ?: return emptyList()
            val first = match.groupValues[1].toIntOrNull() ?: return emptyList()
            val last = match.groups[2]?.value?.let { it.toIntOrNull() ?: return emptyList() } ?: first
            // Android's ARM64 cpu_set_t represents CPU IDs 0 through 1023.
            if (first !in 0..1023 || last !in first..1023) return emptyList()
            first..last
        }.distinct().sorted()
    }

    private fun read(file: File): String? = runCatching { file.readText().trim() }.getOrNull()
}
