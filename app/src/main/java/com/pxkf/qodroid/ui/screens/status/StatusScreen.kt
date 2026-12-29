package com.pxkf.qodroid.ui.screens.status

import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.material3.FilterChip
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Tab
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.unit.dp
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.windowsizeclass.WindowSizeClass
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.hilt.lifecycle.viewmodel.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.pxkf.qodroid.R
import com.pxkf.qodroid.engine.EngineSelection
import com.pxkf.qodroid.engine.HengeStatsSnapshot
import com.pxkf.qodroid.engine.RuntimeAccelerator
import com.pxkf.qodroid.engine.VmState
import com.pxkf.qodroid.util.Bottleneck
import com.pxkf.qodroid.ui.components.AdaptiveContainer
import com.pxkf.qodroid.ui.components.EngineStatsGraph
import com.pxkf.qodroid.ui.components.PodroidChipColors
import com.pxkf.qodroid.ui.components.PodroidGhostButton
import com.pxkf.qodroid.ui.components.PodroidListRow
import com.pxkf.qodroid.ui.components.PodroidSwitch
import com.pxkf.qodroid.ui.components.PodroidSectionHeader
import com.pxkf.qodroid.ui.components.PodroidTopBar
import com.pxkf.qodroid.ui.components.VmLoadGraph
import com.pxkf.qodroid.ui.theme.PodroidTokens
import com.pxkf.qodroid.util.HostMetrics
import com.pxkf.qodroid.util.QemuCpuTopology
import java.util.Locale
import kotlin.math.roundToInt

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun StatusScreen(
    windowSizeClass: WindowSizeClass,
    onNavigateBack: () -> Unit,
    viewModel: StatusViewModel = hiltViewModel(),
) {
    val ui by viewModel.uiState.collectAsStateWithLifecycle()
    val hengeStats by viewModel.hengeStats.collectAsStateWithLifecycle()
    val statsHistory by viewModel.hengeStatsHistory.collectAsStateWithLifecycle()
    val perfLog by viewModel.perfLog.collectAsStateWithLifecycle()
    val exportError by viewModel.exportError.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val metrics = ui.metrics
    val phoneRamUsedMb = (metrics.phoneTotalRamMb - metrics.phoneAvailRamMb).coerceAtLeast(0)
    val phoneStorageUsedGb = (metrics.phoneStorageTotalGb - metrics.phoneStorageAvailGb)
        .coerceAtLeast(0.0)

    Scaffold(
        topBar = {
            PodroidTopBar(
                title = stringResource(R.string.status_page_title),
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(R.string.back))
                    }
                },
            )
        },
    ) { innerPadding ->
        AdaptiveContainer(
            windowSizeClass = windowSizeClass,
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            var page by rememberSaveable { mutableIntStateOf(0) }
            val scrolls = listOf(rememberScrollState(), rememberScrollState(), rememberScrollState())
            Column(Modifier.fillMaxSize()) {
                PrimaryTabRow(selectedTabIndex = page) {
                    listOf(R.string.stats_overview, R.string.stats_engine, R.string.status_phone_section)
                        .forEachIndexed { index, title ->
                            Tab(
                                selected = index == page,
                                onClick = { page = index },
                                selectedContentColor = MaterialTheme.colorScheme.onSurface,
                                unselectedContentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                                text = { Text(stringResource(title)) },
                            )
                        }
                }
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(scrolls[page])
                        .padding(horizontal = PodroidTokens.Spacing.XL, vertical = PodroidTokens.Spacing.LG),
                    verticalArrangement = Arrangement.spacedBy(PodroidTokens.Spacing.MD),
                ) {
                    when (page) {
                        0 -> {
                            PodroidSectionHeader(stringResource(R.string.status_vm_section))
                            Surface(
                                shape = MaterialTheme.shapes.large,
                                color = MaterialTheme.colorScheme.secondaryContainer,
                            ) {
                                Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)) {
                                    PodroidListRow(
                                        label = stringResource(R.string.vm_status),
                                        rightSlot = {
                                            AnimatedContent(
                                                targetState = vmStatusLabel(ui.vmState, ui.uptimeLabel),
                                                label = "status_vm_status",
                                            ) { text ->
                                                Text(
                                                    text = text,
                                                    style = MaterialTheme.typography.bodyMedium,
                                                    color = vmStatusColor(ui.vmState),
                                                    textAlign = TextAlign.End,
                                                )
                                            }
                                        },
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.backend),
                                        value = backendLabel(ui.engineSelection, ui.backendId),
                                        mono = true,
                                    )
                                    if (ui.backendId == "qemu") {
                                        PodroidListRow(
                                            label = stringResource(R.string.runtime_accelerator),
                                            value = when (ui.runtimeAccelerator) {
                                                RuntimeAccelerator.HENGE -> "Henge (vCPU)"
                                                RuntimeAccelerator.TCG -> "TCG (vCPU)"
                                                RuntimeAccelerator.MIXED -> stringResource(R.string.runtime_accelerator_mixed)
                                                RuntimeAccelerator.UNKNOWN -> stringResource(R.string.runtime_accelerator_unknown)
                                            },
                                            mono = true,
                                        )
                                    }
                                }
                            }
                            StatusMetricBar(
                                label = stringResource(R.string.status_vm_ram_allocated),
                                detail = HostMetrics.formatMb(ui.vmRamMb.toLong()),
                                progress = if (metrics.emulatorRssMb != null && ui.vmRamMb > 0) {
                                    HostMetrics.percent(metrics.emulatorRssMb, ui.vmRamMb.toLong())
                                } else null,
                                sublabel = metrics.emulatorRssMb?.let {
                                    stringResource(R.string.status_emulator_rss, HostMetrics.formatMb(it))
                                },
                            )
                            PodroidListRow(
                                label = stringResource(R.string.cpu_cores),
                                value = "${ui.vmCpus}",
                            )
                            // storage.img is the built-in Linux data volume, never the Windows disk.
                            val windowsImage = ui.windowsImageName
                            if (windowsImage != null) {
                                PodroidListRow(
                                    label = stringResource(R.string.status_vm_disk),
                                    value = windowsImage.ifBlank { "—" },
                                )
                            } else {
                                StatusMetricBar(
                                    label = stringResource(R.string.status_vm_disk),
                                    detail = "${HostMetrics.formatGb(metrics.vmDiskImageBytes)} / ${ui.storageSizeGb} GB",
                                    progress = HostMetrics.percent(
                                        metrics.vmDiskImageBytes,
                                        ui.storageSizeGb.toLong() * 1024L * 1024L * 1024L,
                                    ),
                                )
                            }
                            PodroidListRow(
                                label = stringResource(R.string.bandwidth_limit),
                                value = if (ui.bandwidthMbps <= 0) {
                                    stringResource(R.string.bandwidth_unlimited)
                                } else {
                                    "${ui.bandwidthMbps} Mbps"
                                },
                            )
                            PodroidListRow(
                                label = stringResource(R.string.load_balance),
                                value = if (ui.loadBalanceEnabled) {
                                    stringResource(R.string.on)
                                } else {
                                    stringResource(R.string.off)
                                },
                            )
                            PodroidListRow(
                                label = stringResource(R.string.port_forwards),
                                value = "${ui.portForwardCount}",
                            )

                            PodroidSectionHeader(
                                stringResource(R.string.status_vm_load_graph_title),
                                markerShape = CircleShape,
                                topPadding = PodroidTokens.Spacing.SM,
                                bottomPadding = PodroidTokens.Spacing.XS,
                            )
                            VmLoadGraph(
                                samples = ui.vmLoadHistory,
                                currentPercent = ui.vmLoadPercent,
                                unavailableReason = when {
                                    ui.vmState !is VmState.Running -> stringResource(R.string.status_vm_load_stopped)
                                    ui.vmLoadGraphUnavailable == "avf" -> stringResource(R.string.status_vm_load_avf_only)
                                    else -> null
                                },
                                modifier = Modifier.padding(bottom = PodroidTokens.Spacing.SM),
                            )

                            // Performance diagnostics sit directly under the VM CPU load
                            // graph so the two can be read together: the graph shows the
                            // guest's own load, this section shows the HOST side (shared
                            // CPU, swap pressure, temperature) that explains it.
                            PodroidSectionHeader(stringResource(R.string.status_perf_section))
                            // Hidden until the first delta lands. On a locked-down device
                            // /proc/stat and /proc/vmstat are EACCES, but /proc/meminfo and
                            // the thermal zones still work, so the section shows whatever
                            // subset survived rather than nothing at all.
                            val hostCpu = ui.hostCpuPercent
                            // Any surviving signal is enough to show the section; on a
                            // locked-down device that is memory + temperature only.
                            if (ui.diagnosticsReady) {
                                val verdict = perfVerdict(ui.bottleneck)
                                Text(
                                    text = stringResource(verdict.first),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = verdict.second,
                                    modifier = Modifier.fillMaxWidth(),
                                )
                                if (hostCpu != null) {
                                    StatusMetricBar(
                                        label = stringResource(R.string.status_perf_host_cpu),
                                        detail = "${hostCpu.roundToInt()}%",
                                        progress = hostCpu / 100f,
                                    )
                                }
                                // Without /proc/vmstat we only have the NET movement of the
                                // swap level, so say it is an estimate instead of implying a
                                // precise in/out split we cannot measure.
                                val swapIn = ui.swapInKbPerSec
                                val pagingValue = if (swapIn != null) {
                                    stringResource(
                                        R.string.status_perf_swap_rate_value,
                                        formatSwapRate(swapIn),
                                        formatSwapRate(ui.swapOutKbPerSec ?: 0L),
                                    )
                                } else {
                                    stringResource(
                                        R.string.status_perf_swap_rate_net,
                                        formatSwapRate(ui.swapNetKbPerSec),
                                    )
                                }
                                PodroidListRow(
                                    label = stringResource(R.string.status_perf_swap_rate),
                                    value = pagingValue,
                                    mono = true,
                                )
                                if (ui.swapTotalMb > 0) {
                                    PodroidListRow(
                                        label = stringResource(R.string.status_perf_swap_usage),
                                        value = "${HostMetrics.formatMb(ui.swapUsedMb)} / ${HostMetrics.formatMb(ui.swapTotalMb)}",
                                        mono = true,
                                    )
                                }
                                ui.cpuTempC?.let { temp ->
                                    PodroidListRow(
                                        label = stringResource(R.string.status_perf_temperature),
                                        value = "${temp.roundToInt()} °C",
                                        mono = true,
                                    )
                                }
                            }
                            CpuPerformanceDetails(viewModel)
                        }
                        1 -> {
                            PodroidListRow(
                                label = stringResource(R.string.status_cpu_tb_hit),
                                value = hengeStats?.takeIf { ui.vmState is VmState.Running }
                                    ?.tbLookupHitPercent?.let { String.format(Locale.US, "%.1f%%", it) }
                                    ?: stringResource(R.string.status_engine_unavailable),
                                mono = true,
                            )
                            // Aurora engine counters. The engine only emits this block when
                            // the interval is non-zero, so an idle section explains the
                            // switch instead of showing a wall of zero-valued rows.
                            PodroidSectionHeader(stringResource(R.string.status_engine_section))
                            // Runtime parameter log: the engine counters below plus host memory,
                            // CPU, temperature and disk throughput, one line every 2 s, kept in
                            // app storage so a slow run can be analyzed afterwards.
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = stringResource(R.string.status_perflog_title),
                                        style = MaterialTheme.typography.bodyMedium,
                                    )
                                    Text(
                                        text = stringResource(R.string.status_perflog_hint),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                                PodroidSwitch(
                                    checked = ui.perfLogAutoStart,
                                    onCheckedChange = { on ->
                                        viewModel.clearExportError()
                                        viewModel.setPerfLogAutoStart(on)
                                    },
                                )
                            }
                            Text(
                                text = if (perfLog.running) {
                                    stringResource(
                                        R.string.status_perflog_status_running,
                                        perfLog.samples,
                                        formatBytes(perfLog.bytes),
                                        perfLog.file?.name ?: "",
                                    )
                                } else {
                                    stringResource(R.string.status_perflog_status_idle)
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            perfLog.lastError?.let { message ->
                                Text(
                                    text = stringResource(R.string.status_perflog_error, message),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.error,
                                )
                            }
                            PodroidGhostButton(
                                text = stringResource(R.string.status_perflog_export),
                                enabled = perfLog.file != null,
                                onClick = { viewModel.clearExportError(); viewModel.exportPerfLog(context) },
                            )
                            val interval = ui.hengeStatsInterval
                            FlowRow(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(PodroidTokens.Spacing.XS),
                            ) {
                                for (seconds in listOf(0, 1, 2, 5)) {
                                    FilterChip(
                                        selected = interval == seconds,
                                        onClick = {
                                            viewModel.clearExportError()
                                            viewModel.setHengeStatsInterval(seconds)
                                        },
                                        label = { Text(engineIntervalLabel(seconds)) },
                                        colors = PodroidChipColors(),
                                    )
                                }
                            }
                            if (interval == 0) {
                                Text(
                                    text = stringResource(R.string.status_engine_disabled),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                                Text(
                                    text = stringResource(R.string.status_engine_disabled_hint),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            } else {
                                if (hengeStats == null) {
                                    Text(
                                        text = stringResource(R.string.status_engine_restart_hint),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                                hengeStats?.let { s ->
                                    val latestUptime = statsHistory.lastOrNull()?.uptimeSec ?: 0.0
                                    val window = statsHistory.filter { it.uptimeSec >= latestUptime - 60.0 }
                                    EngineStatsGraph(
                                        samples = window.mapNotNull { it.guestMips },
                                        currentValue = s.guestMips,
                                        valueLabel = stringResource(R.string.status_engine_guest_mips),
                                        unavailableReason = if (s.guestMips == null) stringResource(R.string.status_engine_unavailable) else null,
                                    )
                                    PodroidSectionHeader(stringResource(R.string.stats_jit))
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_blocks),
                                        value = formatRate(s.blocksPerSec) + " /s",
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_translate),
                                        value = formatRate(s.translatedPerSec) + " /s · " +
                                            String.format(Locale.US, "%.1f%%", s.translateTimePercent),
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_translate_latency),
                                        value = s.translateMicros?.let { String.format(Locale.US, "%.1f µs", it) }
                                            ?: stringResource(R.string.status_engine_unavailable),
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_cache),
                                        value = "${s.blocksHeld} · " +
                                            String.format(Locale.US, "%.1f MiB", s.jitMb) +
                                            (s.jitCapacityMb?.let { " / $it MiB" } ?: ""),
                                        mono = true,
                                    )
                                    PodroidSectionHeader(stringResource(R.string.stats_mmu))
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_slow_mem),
                                        value = formatRate(s.slowMemPerSec) + " /s",
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_tlb),
                                        value = formatRate(s.tlbFlushPerSec) + " /s · " +
                                            (s.refillWalksPerSec?.let { formatRate(it) + " walks/s" }
                                                ?: stringResource(R.string.status_engine_unavailable)),
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_ijc),
                                        value = formatRate(s.ijcFillsPerSec) + " /s · " +
                                            formatRate(s.ijcResetsPerSec) + " resets/s",
                                        mono = true,
                                    )
                                    PodroidSectionHeader(stringResource(R.string.stats_events))
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_sysreg),
                                        value = formatRate(s.sysregPerSec) + " /s",
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_irq),
                                        value = formatRate(s.interruptsPerSec) + " / " +
                                            formatRate(s.exceptionsPerSec) + " /s",
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_idle),
                                        value = String.format(Locale.US, "%.1f%%", s.idlePercent),
                                        mono = true,
                                    )
                                    PodroidListRow(
                                        label = stringResource(R.string.status_engine_aot),
                                        value = s.aotHitPercent?.let { String.format(Locale.US, "%.1f%%", it) }
                                            ?: stringResource(R.string.status_engine_unavailable),
                                        mono = true,
                                    )
                                    if (s.vcpuGuestInsnsPerSec.isNotEmpty()) PodroidSectionHeader(stringResource(R.string.stats_cpu))
                                    s.vcpuGuestInsnsPerSec.forEachIndexed { index, mips ->
                                        PodroidListRow(
                                            label = stringResource(R.string.status_engine_vcpu, index),
                                            value = String.format(Locale.US, "%.1f MIPS", mips / 1_000_000.0),
                                            mono = true,
                                        )
                                    }
                                }
                                PodroidGhostButton(
                                    text = stringResource(R.string.status_engine_export),
                                    enabled = hengeStats != null,
                                    onClick = { viewModel.exportStats(context) },
                                )
                            }
                            exportError?.let { message ->
                                Text(
                                    text = message,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.error,
                                )
                            }
                        }
                        else -> {
                            PodroidSectionHeader(
                                stringResource(R.string.status_phone_section),
                                topPadding = PodroidTokens.Spacing.XS,
                            )
                            StatusMetricBar(
                                label = stringResource(R.string.ram_label),
                                detail = "${HostMetrics.formatMb(phoneRamUsedMb)} / ${HostMetrics.formatMb(metrics.phoneTotalRamMb)}",
                                progress = HostMetrics.percent(phoneRamUsedMb, metrics.phoneTotalRamMb),
                            )
                            StatusMetricBar(
                                label = stringResource(R.string.storage),
                                detail = "${HostMetrics.formatGb(phoneStorageUsedGb)} / ${HostMetrics.formatGb(metrics.phoneStorageTotalGb)}",
                                progress = HostMetrics.percent(phoneStorageUsedGb, metrics.phoneStorageTotalGb),
                            )
                            PodroidListRow(
                                label = stringResource(R.string.cpu_cores),
                                value = "${metrics.phoneCpuCores}",
                            )
                            // /proc/loadavg is SELinux-blocked for third-party apps on modern
                            // Android, so this is usually absent; hide the row rather than
                            // show a permanent placeholder.
                            if (metrics.loadAvg1 != null) {
                                PodroidListRow(
                                    label = stringResource(R.string.status_load_average),
                                    value = String.format(
                                        "%.2f · %.2f · %.2f",
                                        metrics.loadAvg1,
                                        metrics.loadAvg5,
                                        metrics.loadAvg15,
                                    ),
                                    mono = true,
                                )
                            }

                            PodroidListRow(
                                label = stringResource(R.string.phone_ip),
                                value = ui.phoneIp,
                                mono = true,
                            )
                            // A phone can hold several addresses at once (mobile data plus a WiFi or
                            // USB tether). Forwards listen on all of them, so listing the rest saves
                            // the user guessing which one a given PC can actually reach.
                            ui.phoneAddresses
                                .filter { it.address != ui.phoneIp }
                                .forEach { extra ->
                                    PodroidListRow(
                                        label = stringResource(R.string.phone_ip_also, extra.iface),
                                        value = extra.address,
                                        mono = true,
                                    )
                                }
                        }
                    }
                    Text(
                        text = stringResource(R.string.status_refresh_hint),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = PodroidTokens.Spacing.SM),
                    )
                }
            }
        }
    }
}

@Composable
private fun StatusMetricBar(
    label: String,
    detail: String,
    progress: Float?,
    sublabel: String? = null,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = PodroidTokens.Spacing.SM),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            Text(
                detail,
                modifier = Modifier.weight(1.6f),
                textAlign = TextAlign.End,
                style = MaterialTheme.typography.bodyMedium,
                fontFamily = FontFamily.Monospace,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (progress != null) {
            Spacer(Modifier.height(PodroidTokens.Spacing.XS))
            LinearProgressIndicator(
                progress = { progress },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (sublabel != null) {
            Spacer(Modifier.height(PodroidTokens.Spacing.XS))
            Text(
                sublabel,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun vmStatusLabel(vmState: VmState, uptime: String?): String = when (vmState) {
    is VmState.Running -> uptime?.let { "${stringResource(R.string.status_running)} · $it" }
        ?: stringResource(R.string.status_running)
    is VmState.Starting -> stringResource(R.string.status_starting)
    is VmState.Error -> stringResource(R.string.status_error)
    else -> stringResource(R.string.status_stopped)
}

/** Maps the VM lifecycle to the status colour shown next to its label. */
@Composable
private fun vmStatusColor(vmState: VmState): Color = when (vmState) {
    is VmState.Running -> PodroidTokens.Accent
    is VmState.Starting -> PodroidTokens.Amber
    is VmState.Error -> PodroidTokens.Red
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}

/** Maps a diagnosis to a user-facing sentence + the color that conveys its severity. */
@Composable
private fun perfVerdict(bottleneck: Bottleneck): Pair<Int, Color> = when (bottleneck) {
    Bottleneck.MEMORY -> R.string.status_perf_memory to MaterialTheme.colorScheme.error
    Bottleneck.HOST_CPU -> R.string.status_perf_host_cpu_verdict to MaterialTheme.colorScheme.error
    Bottleneck.VM_CPU -> R.string.status_perf_vm_cpu to MaterialTheme.colorScheme.tertiary
    Bottleneck.THERMAL -> R.string.status_perf_thermal to MaterialTheme.colorScheme.tertiary
    Bottleneck.NONE -> R.string.status_perf_none to MaterialTheme.colorScheme.primary
}

/** Paging throughput: KB/s below 1 MB/s, MB/s above. */
private fun formatSwapRate(kbPerSec: Long): String =
    if (kbPerSec >= 1024) String.format("%.0f MB/s", kbPerSec / 1024.0) else "$kbPerSec KB/s"

@Composable
private fun engineIntervalLabel(seconds: Int): String = when (seconds) {
    0 -> stringResource(R.string.status_engine_interval_off)
    1 -> stringResource(R.string.status_engine_interval_1s)
    2 -> stringResource(R.string.status_engine_interval_2s)
    else -> stringResource(R.string.status_engine_interval_5s)
}

/** Compact rate: 1234 -> "1.2K", 2500000 -> "2.50M". */
private fun formatRate(value: Double): String = when {
    value >= 1_000_000.0 -> String.format(Locale.US, "%.2fM", value / 1_000_000.0)
    value >= 1_000.0 -> String.format(Locale.US, "%.1fK", value / 1_000.0)
    else -> String.format(Locale.US, "%.0f", value)
}

private fun formatBytes(bytes: Long): String = when {
    bytes >= 1L shl 20 -> String.format(Locale.US, "%.1f MB", bytes / 1048576.0)
    bytes >= 1L shl 10 -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
    else -> "$bytes B"
}

@Composable
private fun backendLabel(selection: EngineSelection, activeId: String): String {
    val activeLabel = if (activeId == "avf") stringResource(R.string.avf_kvm) else "QEMU"
    return when (selection) {
        EngineSelection.AUTO -> "${stringResource(R.string.auto)} ($activeId)"
        // Forced AVF but the actual pick fell back to QEMU (device can't run
        // AVF) - say so instead of claiming AVF is active.
        EngineSelection.AVF -> if (activeId == "avf") activeLabel else activeLabel + stringResource(R.string.backend_fallback_suffix)
        EngineSelection.QEMU -> activeLabel
    }
}

@Composable
private fun CpuPerformanceDetails(viewModel: StatusViewModel) {
    val details by viewModel.cpuDetails.collectAsStateWithLifecycle()
    val missing = stringResource(R.string.status_engine_unavailable)
    val thermalLabels = when (details.thermalStatus) {
        0 -> R.string.status_cpu_thermal_none
        1 -> R.string.status_cpu_thermal_light
        2 -> R.string.status_cpu_thermal_moderate
        3 -> R.string.status_cpu_thermal_severe
        4 -> R.string.status_cpu_thermal_critical
        5 -> R.string.status_cpu_thermal_emergency
        6 -> R.string.status_cpu_thermal_shutdown
        else -> R.string.status_engine_unavailable
    }
    PodroidListRow(
        label = stringResource(R.string.status_cpu_thermal),
        value = stringResource(thermalLabels),
    )
    PodroidListRow(
        label = stringResource(R.string.status_cpu_recommended_vcpus),
        value = details.recommendedVcpus?.toString() ?: missing,
    )
    PodroidSectionHeader(stringResource(R.string.status_cpu_frequency))
    if (details.cores.isEmpty()) Text(missing)
    details.cores.forEach { core ->
        val label = when (core.tier) {
            QemuCpuTopology.Tier.PRIME -> stringResource(R.string.status_cpu_prime)
            QemuCpuTopology.Tier.PERFORMANCE -> stringResource(R.string.status_cpu_performance)
            QemuCpuTopology.Tier.EFFICIENCY -> stringResource(R.string.status_cpu_efficiency)
            null -> missing
        }
        val frequency = core.actualKhz?.let { "${it / 1000} MHz" } ?: missing
        val maxFrequency = core.maxKhz?.let { "${it / 1000} MHz" } ?: missing
        PodroidListRow(
            label = stringResource(R.string.status_cpu_core_label, core.id, label),
            value = stringResource(R.string.status_cpu_core_frequency, frequency, maxFrequency),
        )
        Text(
            text = stringResource(
                R.string.status_cpu_core_capacity,
                core.capacity?.toString() ?: missing,
                core.policyKhz?.let { "${it / 1000} MHz" } ?: missing,
            ),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }

    PodroidSectionHeader(stringResource(R.string.status_cpu_thread_usage))
    val threads = details.threads
    if (threads == null) Text(missing)
    threads.orEmpty().forEach { thread ->
        val name = thread.vcpu?.let { stringResource(R.string.status_engine_vcpu, it) } ?: thread.name
        PodroidListRow(
            label = "$name · ${thread.tid}",
            value = thread.percent?.let { "${it.roundToInt()}%" } ?: missing,
            mono = true,
        )
    }
}
