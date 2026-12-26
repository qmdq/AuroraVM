package com.pxkf.qodroid.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.pxkf.qodroid.ui.theme.PodroidTokens

/** Label with an optional leading icon, shared by the three button styles. */
@Composable
private fun ButtonLabel(text: String, icon: ImageVector?) {
    if (icon != null) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(18.dp),
        )
        Spacer(Modifier.width(PodroidTokens.Spacing.SM))
    }
    Text(
        text,
        style = MaterialTheme.typography.titleMedium,
        fontWeight = FontWeight.Medium,
        // Buttons must never wrap their label (narrow split buttons would
        // otherwise fold "QEMU 参数" onto two lines).
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun PodroidPrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: ImageVector? = null,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.fillMaxWidth().height(PodroidTokens.Control.Button),
        shape = RoundedCornerShape(PodroidTokens.Radius.Button),
        colors = ButtonDefaults.buttonColors(
            // colorScheme.primary/onPrimary, not the fixed Accent literal, so the
            // primary button re-tints when the user enables dynamic color (the
            // fixed theme maps primary = Accent, so the default look is identical).
            containerColor = MaterialTheme.colorScheme.primary,
            contentColor   = MaterialTheme.colorScheme.onPrimary,
        ),
        contentPadding = ButtonDefaults.ContentPadding,
    ) {
        ButtonLabel(text, icon)
    }
}

@Composable
fun PodroidGhostButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: ImageVector? = null,
) {
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.fillMaxWidth().height(PodroidTokens.Control.Button),
        shape = RoundedCornerShape(PodroidTokens.Radius.Button),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        colors = ButtonDefaults.outlinedButtonColors(
            contentColor = MaterialTheme.colorScheme.onSurface,
        ),
    ) {
        ButtonLabel(text, icon)
    }
}

@Composable
fun PodroidDestructiveButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: ImageVector? = null,
) {
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.fillMaxWidth().height(PodroidTokens.Control.Button),
        shape = RoundedCornerShape(PodroidTokens.Radius.Button),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.6f)),
        colors = ButtonDefaults.outlinedButtonColors(
            // Red label AND red border: this is the one button style that
            // means "you lose work if you tap me", so it must not read as a
            // neutral secondary action at a glance.
            contentColor = MaterialTheme.colorScheme.error,
        ),
    ) {
        ButtonLabel(text, icon)
    }
}
