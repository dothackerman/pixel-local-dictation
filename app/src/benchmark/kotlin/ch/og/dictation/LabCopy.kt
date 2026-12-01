package ch.og.dictation

import android.text.Editable
import android.view.ActionMode
import android.widget.TextView

/**
 * The lab build's selection Copy (and Cut): hands the selected text to [copy] instead of the system
 * clipboard, then closes the selection's action [mode]. False when nothing is selected.
 */
internal fun TextView.copySelectionInApp(copy: (String) -> Unit, mode: ActionMode?, cut: Boolean = false): Boolean {
    if (!hasSelection()) return false
    val start = minOf(selectionStart, selectionEnd)
    val end = maxOf(selectionStart, selectionEnd)
    copy(text.substring(start, end))
    if (cut) (text as Editable).delete(start, end)
    mode?.finish()
    return true
}
