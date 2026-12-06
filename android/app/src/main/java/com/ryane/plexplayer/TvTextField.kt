package com.ryane.plexplayer

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * A text box. On the phone it is the normal field. On the TV it is a plain focusable box that
 * only opens the keyboard when you press OK on it, and closes again on Done or Back.
 */
@Composable
fun PrexTextField(
    value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier,
    label: String? = null, placeholder: String? = null, singleLine: Boolean = false, minLines: Int = 1,
    imeAction: ImeAction = ImeAction.Done, onAction: (() -> Unit)? = null,
) {
    if (!Relay.on) {
        OutlinedTextField(
            value, onChange, modifier = modifier,
            label = label?.let { { Text(it) } }, placeholder = placeholder?.let { { Text(it, fontSize = 13.sp) } },
            singleLine = singleLine, minLines = minLines,
            keyboardOptions = KeyboardOptions(imeAction = imeAction),
            keyboardActions = KeyboardActions(onAny = { onAction?.invoke() }),
        )
        return
    }
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(10.dp)
    var editing by remember { mutableStateOf(false) }
    if (!editing) {
        Box(modifier.heightIn(min = 56.dp).border(1.dp, cs.outline, shape).tvFocus({ editing = true }, shape).padding(14.dp)) {
            Column {
                if (label != null) Text(label, fontSize = 12.sp, color = cs.onSurfaceVariant)
                if (value.isEmpty()) Text(placeholder ?: "Press OK to type", fontSize = 16.sp, color = cs.onSurfaceVariant)
                else Text(value, fontSize = 18.sp)
            }
        }
    } else {
        val fr = remember { FocusRequester() }
        var hadFocus by remember { mutableStateOf(false) }
        LaunchedEffect(Unit) { fr.requestFocus() }
        BackHandler { editing = false }
        OutlinedTextField(
            value, onChange,
            modifier = modifier.focusRequester(fr).onFocusChanged { if (it.isFocused) hadFocus = true else if (hadFocus) editing = false },
            label = label?.let { { Text(it) } }, placeholder = placeholder?.let { { Text(it, fontSize = 13.sp) } },
            singleLine = singleLine, minLines = minLines,
            keyboardOptions = KeyboardOptions(imeAction = imeAction),
            keyboardActions = KeyboardActions(onAny = { editing = false; onAction?.invoke() }),
        )
    }
}
