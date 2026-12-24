package com.pxkf.qodroid.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import com.pxkf.qodroid.R
import com.pxkf.qodroid.ui.theme.PodroidTokens
import java.util.Locale

/**
 * Sparkline for one engine counter over the retained interval history. The
 * y-axis auto-scales to the window, so a falling or rising rate stays legible
 * without a fixed maximum that would flatten normal desktop workloads.
 */
@Composable
fun EngineStatsGraph(
    samples: List<Double>,
    currentValue: Double?,
    valueLabel: String,
    modifier: Modifier = Modifier,
    unavailableReason: String? = null,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        Column(Modifier.padding(16.dp)) {
            Text(valueLabel, style = MaterialTheme.typography.labelLarge)
            if (unavailableReason != null || currentValue == null) {
                Text(unavailableReason ?: stringResource(R.string.status_engine_unavailable))
                return@Column
            }
            Text(
                stringResource(R.string.status_engine_guest_mips_value, String.format(Locale.US, "%.1f", currentValue)),
                style = MaterialTheme.typography.headlineMedium,
                fontFamily = FontFamily.Monospace,
                color = MaterialTheme.colorScheme.primary,
            )
            val lineColor = MaterialTheme.colorScheme.primary
            val fillColor = lineColor.copy(alpha = 0.18f)
            val gridColor = MaterialTheme.colorScheme.outlineVariant
            Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(96.dp),
            ) {
                val w = size.width
                val h = size.height
                val pad = 4f
                for (fraction in listOf(0.25f, 0.5f, 0.75f)) {
                    val y = h - pad - (h - 2 * pad) * fraction
                    drawLine(gridColor, Offset(pad, y), Offset(w - pad, y), strokeWidth = 1f)
                }
                if (samples.isEmpty()) return@Canvas
                if (samples.size == 1) {
                    drawCircle(lineColor, 3.dp.toPx(), Offset(w - pad, if (samples.first() > 0) pad else h - pad))
                    return@Canvas
                }

                val max = (samples.maxOrNull() ?: 0.0).coerceAtLeast(1.0)
                val stepX = (w - 2 * pad) / (samples.size - 1).coerceAtLeast(1)
                val points = samples.mapIndexed { i, value ->
                    val x = pad + i * stepX
                    val y = h - pad - (value / max).toFloat().coerceIn(0f, 1f) * (h - 2 * pad)
                    Offset(x, y)
                }
                val fillPath = Path().apply {
                    moveTo(points.first().x, h - pad)
                    points.forEach { lineTo(it.x, it.y) }
                    lineTo(points.last().x, h - pad)
                    close()
                }
                drawPath(fillPath, fillColor)
                for (i in 0 until points.lastIndex) {
                    drawLine(
                        color = lineColor,
                        start = points[i],
                        end = points[i + 1],
                        strokeWidth = 3f,
                        cap = StrokeCap.Round,
                    )
                }
            }
            Text(
                text = stringResource(R.string.status_engine_graph_axis),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = PodroidTokens.Spacing.XS),
            )
        }
    }
}
