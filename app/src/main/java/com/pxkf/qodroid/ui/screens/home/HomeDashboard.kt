package com.pxkf.qodroid.ui.screens.home

import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Dangerous
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Storage
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.MenuDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.pxkf.qodroid.R
import com.pxkf.qodroid.engine.VmArch
import com.pxkf.qodroid.engine.VmMode
import com.pxkf.qodroid.engine.VmState
import com.pxkf.qodroid.engine.avf.AvfFailureGuidance
import com.pxkf.qodroid.ui.components.PodroidCard
import com.pxkf.qodroid.ui.components.PodroidDestructiveButton
import com.pxkf.qodroid.ui.components.PodroidGhostButton
import com.pxkf.qodroid.ui.components.PodroidPrimaryButton
import com.pxkf.qodroid.ui.components.PodroidStatus
import com.pxkf.qodroid.ui.components.PodroidStatusColors
import com.pxkf.qodroid.ui.theme.PodroidTokens
import java.util.Locale

private fun tempText(c: Float, unknown: String): String =
    if (c == Float.MIN_VALUE) unknown else String.format(Locale.US, "%.1f°C", c)

/** CPU hotspot above this (°C) sustained VM performance is likely throttled. */
private const val HIGH_CPU_TEMP_THRESHOLD_C = 75f

/** Above this battery temperature (°C) a start is gated behind a risk confirmation. */
private const val HIGH_TEMP_THRESHOLD_C = 45f

/**
 * The top of the home page: what is running, how it is configured, and the
 * three readings that explain a slow session (CPU heat, battery heat, the
 * SoC it runs on). State is a tinted pill rather than a giant word: the title
 * stays "what", the pill and the dot say "how".
 */
@Composable
fun HomeStatusCard(
    isStarting: Boolean,
    isRunning: Boolean,
    isStopping: Boolean,
    vmState: VmState,
    bootStage: String,
    meta: HomeMeta,
    uptimeLabel: String?,
    batteryTempC: Float,
    cpuTempC: Float,
    avfBootFailure: Boolean = false,
    avfFailureAdvice: AvfFailureGuidance.Advice = AvfFailureGuidance.Advice.SWITCH_TO_QEMU,
    avfNetWorkaroundFailed: Boolean = false,
    onUseOneCore: () -> Unit = {},
    onSwitchToQemu: () -> Unit = {},
    onRetry: () -> Unit = {},
    vmMode: VmMode = VmMode.LINUX,
    vmArch: VmArch = VmArch.ARM64,
) {
    val statusText = when {
        isStopping -> stringResource(R.string.status_stopping)
        isStarting -> stringResource(R.string.status_starting)
        isRunning  -> stringResource(R.string.status_running)
        vmState is VmState.Error -> stringResource(R.string.error_title)
        else       -> stringResource(R.string.status_stopped)
    }
    val statusColor = when {
        vmState is VmState.Error -> MaterialTheme.colorScheme.error
        isStopping || isStarting -> MaterialTheme.colorScheme.tertiary
        isRunning  -> MaterialTheme.colorScheme.primary
        else       -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    PodroidCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            AnimatedContent(targetState = statusText to statusColor, label = "home_vm_status") { (text, color) ->
                HomeStatePill(text = text, color = color)
            }
            Spacer(Modifier.weight(1f))
            Text(
                text = meta.resourcesLabel,
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Text(
            text = stringResource(if (vmMode == VmMode.WINDOWS) R.string.dual_terminal_windows else R.string.dual_terminal_linux) +
                " · " + if (vmArch == VmArch.X86_64) "x86_64" else "ARM64",
            style = MaterialTheme.typography.headlineSmall,
            modifier = Modifier.padding(top = PodroidTokens.Spacing.MD),
        )
        Row(
            modifier = Modifier.padding(top = PodroidTokens.Spacing.XS),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (isStopping) {
                CircularProgressIndicator(
                    modifier = Modifier.size(14.dp),
                    strokeWidth = 2.dp,
                    color = MaterialTheme.colorScheme.tertiary,
                )
                Spacer(Modifier.width(PodroidTokens.Spacing.SM))
                Text(
                    text = stringResource(R.string.stopping_vm),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else {
                val (dot, label) = when {
                    isRunning  -> PodroidStatusColors.Running  to (uptimeLabel ?: stringResource(R.string.up))
                    isStarting -> PodroidStatusColors.Starting to bootStage.ifEmpty { stringResource(R.string.status_starting) }
                    else       -> PodroidStatusColors.Stopped  to stringResource(R.string.status_idle)
                }
                PodroidStatus(label = label, dotColor = dot)
            }
        }

        HorizontalDivider(
            modifier = Modifier.padding(vertical = PodroidTokens.Spacing.LG),
            color = MaterialTheme.colorScheme.outlineVariant,
        )
        val cpuHas = cpuTempC != Float.MIN_VALUE
        val cpuHot = cpuHas && cpuTempC >= HIGH_CPU_TEMP_THRESHOLD_C
        val battHas = batteryTempC != Float.MIN_VALUE
        HomeMetricsRow(
            listOf(
                HomeMetric(
                    label = stringResource(R.string.home_cpu_temp_label),
                    value = tempText(cpuTempC, stringResource(R.string.home_cpu_temp_unknown)),
                    valueColor = if (cpuHot) MaterialTheme.colorScheme.error else null,
                ),
                HomeMetric(
                    label = stringResource(R.string.home_battery_temp_label),
                    value = tempText(batteryTempC, stringResource(R.string.home_battery_temp_unknown)),
                    valueColor = if (battHas && batteryTempC >= HIGH_TEMP_THRESHOLD_C) MaterialTheme.colorScheme.error else null,
                ),
                HomeMetric(
                    label = stringResource(R.string.home_cpu_model_label),
                    value = meta.cpuModel.ifEmpty { "--" },
                    // A SoC name is long: the cell shrinks it rather than wrapping.
                    compact = true,
                ),
            ),
        )

        if (avfNetWorkaroundFailed) {
            Text(
                text = stringResource(R.string.avf_net_workaround_failed),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(top = PodroidTokens.Spacing.MD),
            )
        }
        if (vmState is VmState.Error) {
            Text(
                text = vmState.message,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(top = PodroidTokens.Spacing.MD),
            )
            if (avfBootFailure) {
                Text(
                    text = stringResource(
                        if (avfFailureAdvice == AvfFailureGuidance.Advice.TRY_ONE_CORE)
                            R.string.avf_boot_failed_try_one_core
                        else
                            R.string.avf_boot_failed_switch_qemu
                    ),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = PodroidTokens.Spacing.SM),
                )
                Spacer(Modifier.height(PodroidTokens.Spacing.MD))
                if (avfFailureAdvice == AvfFailureGuidance.Advice.TRY_ONE_CORE) {
                    PodroidPrimaryButton(
                        text = stringResource(R.string.avf_action_use_one_core),
                        onClick = onUseOneCore,
                    )
                    Spacer(Modifier.height(PodroidTokens.Spacing.SM))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(PodroidTokens.Spacing.SM)) {
                    PodroidGhostButton(
                        text = stringResource(R.string.avf_action_switch_qemu),
                        onClick = onSwitchToQemu,
                        modifier = Modifier.weight(1f),
                    )
                    PodroidGhostButton(
                        text = stringResource(R.string.avf_action_retry),
                        onClick = onRetry,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }
    }
}

/** Tinted state tag: the one place on the page where the state colour is loud. */
@Composable
private fun HomeStatePill(text: String, color: Color) {
    Surface(
        shape = RoundedCornerShape(PodroidTokens.Radius.Chip),
        color = color.copy(alpha = 0.16f),
        contentColor = color,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelMedium,
            modifier = Modifier.padding(horizontal = PodroidTokens.Spacing.SM + 2.dp, vertical = 4.dp),
        )
    }
}

private data class HomeMetric(val label: String, val value: String, val valueColor: Color? = null, val compact: Boolean = false)

/** Three readings in one row, divided by hairlines: label above, value below. */
@Composable
private fun HomeMetricsRow(items: List<HomeMetric>) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        items.forEachIndexed { index, item ->
            if (index > 0) {
                Box(
                    modifier = Modifier
                        .padding(horizontal = PodroidTokens.Spacing.LG)
                        .width(1.dp)
                        .height(36.dp)
                        .background(MaterialTheme.colorScheme.outlineVariant),
                )
            }
            Column(Modifier.weight(1f)) {
                Text(
                    text = item.label,
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = item.value,
                    style = if (item.compact) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                    color = item.valueColor ?: MaterialTheme.colorScheme.onSurface,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

private data class HomeMenuItem(
    val label: String,
    val icon: ImageVector,
    val onClick: () -> Unit,
    val destructive: Boolean = false,
)

/**
 * The action area of the home page. The primary action is the only filled
 * button; everything with consequences (shut down, restart, force stop) is
 * either the outlined button next to it or behind the overflow menu, never a
 * neighbour of the same weight, so a thumb slip cannot reboot the guest. Each
 * consequential action still asks for confirmation on the caller's side.
 *
 * Horizontal is the phone/portrait bar pinned under the scrolling content;
 * vertical is the landscape column, where the menu items become plain buttons.
 */
@Composable
fun HomeActionPanel(
    isRunning: Boolean,
    isStarting: Boolean,
    isStopping: Boolean,
    vmState: VmState,
    isWindowsMode: Boolean,
    onStart: () -> Unit,
    onStop: () -> Unit,
    onPowerOff: () -> Unit,
    onRestart: () -> Unit,
    onOpenTerminal: () -> Unit,
    onOpenX11: () -> Unit,
    onBackup: () -> Unit,
    onStatus: () -> Unit,
    onQemuSettings: () -> Unit,
    modifier: Modifier = Modifier,
    vertical: Boolean = false,
) {
    val tools = listOf(
        HomeMenuItem(stringResource(R.string.home_action_backup), Icons.Default.Storage, onBackup),
        HomeMenuItem(stringResource(R.string.status_page_title), Icons.Default.MonitorHeart, onStatus),
        HomeMenuItem(stringResource(R.string.home_action_qemu), Icons.Default.Build, onQemuSettings),
    )
    val power = listOf(
        // Shut down first: the clean ACPI path, then the two hard actions.
        HomeMenuItem(stringResource(R.string.home_power_off), Icons.Default.PowerSettingsNew, onPowerOff),
        HomeMenuItem(stringResource(R.string.restart), Icons.Default.Refresh, onRestart),
        HomeMenuItem(stringResource(R.string.home_force_stop), Icons.Default.Dangerous, onStop, destructive = true),
    )
    val primaryLabel = when {
        isRunning && isWindowsMode -> stringResource(R.string.windows_x11_preview_open)
        isRunning -> stringResource(R.string.open_terminal)
        vmState is VmState.Error -> stringResource(R.string.try_again)
        isStopping -> stringResource(R.string.stopping_action)
        else -> stringResource(R.string.start_vm)
    }
    val primaryIcon = when {
        isRunning -> Icons.Default.PlayArrow
        vmState is VmState.Error -> Icons.Default.Refresh
        else -> Icons.Default.PlayArrow
    }
    Surface(
        modifier = modifier.fillMaxWidth(),
        color = MaterialTheme.colorScheme.background,
    ) {
        // The bar sits over scrolling content: a hairline says where the page
        // ends and the bar begins, so a card cut off underneath reads as
        // "more above" rather than as a rendering glitch.
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        if (vertical) {
            Column(
                modifier = Modifier.padding(PodroidTokens.Spacing.LG),
                verticalArrangement = Arrangement.spacedBy(PodroidTokens.Spacing.SM),
            ) {
                when {
                    isStopping -> PodroidPrimaryButton(primaryLabel, {}, enabled = false)
                    isStarting -> PodroidDestructiveButton(stringResource(R.string.home_force_stop), onStop)
                    else -> {
                        PodroidPrimaryButton(primaryLabel, onStartOrOpen(isRunning, isWindowsMode, onStart, onOpenTerminal, onOpenX11), icon = primaryIcon)
                        if (isRunning) {
                            PodroidGhostButton(stringResource(R.string.home_power_off), onPowerOff, icon = Icons.Default.PowerSettingsNew)
                        }
                    }
                }
                // Shut down already has its own button here; the column lists
                // only the hard actions.
                if (isRunning) power.drop(1).forEach { VerticalMenuItem(it) }
                tools.forEach { VerticalMenuItem(it) }
            }
        } else {
            var menuOpen by remember { mutableStateOf(false) }
            Row(
                modifier = Modifier.padding(
                    start = PodroidTokens.Spacing.LG,
                    end = PodroidTokens.Spacing.SM,
                    top = PodroidTokens.Spacing.MD,
                    bottom = PodroidTokens.Spacing.SM,
                ),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(PodroidTokens.Spacing.SM),
            ) {
                when {
                    isStopping -> PodroidPrimaryButton(primaryLabel, {}, enabled = false, modifier = Modifier.weight(1f))
                    isStarting -> PodroidDestructiveButton(stringResource(R.string.home_force_stop), onStop, modifier = Modifier.weight(1f))
                    isRunning -> {
                        PodroidPrimaryButton(
                            text = primaryLabel,
                            onClick = onStartOrOpen(true, isWindowsMode, onStart, onOpenTerminal, onOpenX11),
                            icon = primaryIcon,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    else -> PodroidPrimaryButton(primaryLabel, onStart, icon = primaryIcon, modifier = Modifier.weight(1f))
                }
                Box {
                    IconButton(onClick = { menuOpen = true }) {
                        Icon(Icons.Default.MoreVert, contentDescription = stringResource(R.string.more_actions))
                    }
                    DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                        if (isRunning) {
                            power.forEach { item ->
                                DropdownMenuItem(
                                    text = { Text(item.label) },
                                    leadingIcon = { Icon(item.icon, contentDescription = null) },
                                    onClick = { menuOpen = false; item.onClick() },
                                    colors = if (item.destructive) {
                                        MenuDefaults.itemColors(textColor = MaterialTheme.colorScheme.error)
                                    } else {
                                        MenuDefaults.itemColors()
                                    },
                                )
                            }
                            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                        }
                        tools.forEach { item ->
                            DropdownMenuItem(
                                text = { Text(item.label) },
                                leadingIcon = { Icon(item.icon, contentDescription = null) },
                                onClick = { menuOpen = false; item.onClick() },
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun onStartOrOpen(
    isRunning: Boolean,
    isWindowsMode: Boolean,
    onStart: () -> Unit,
    onOpenTerminal: () -> Unit,
    onOpenX11: () -> Unit,
): () -> Unit = when {
    !isRunning -> onStart
    isWindowsMode -> onOpenX11
    else -> onOpenTerminal
}

@Composable
private fun VerticalMenuItem(item: HomeMenuItem) {
    if (item.destructive) {
        PodroidDestructiveButton(item.label, item.onClick, icon = item.icon)
    } else {
        PodroidGhostButton(item.label, item.onClick, icon = item.icon)
    }
}
