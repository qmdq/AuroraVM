package com.pxkf.qodroid.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.dp
import com.pxkf.qodroid.ui.theme.PodroidTokens

/**
 * The one container style for page sections: a tonal surface one step above the
 * background with a hairline border, 8 dp corners and 16 dp padding. No nested
 * cards: things that need their own frame inside a card use list rows and
 * dividers instead.
 */
@Composable
fun PodroidCard(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(PodroidTokens.Radius.Card),
    contentPadding: PaddingValues = PaddingValues(PodroidTokens.Spacing.LG),
    content: @Composable ColumnScope.() -> Unit,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = shape,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        contentColor = MaterialTheme.colorScheme.onSurface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier.padding(contentPadding),
            content = content,
        )
    }
}
