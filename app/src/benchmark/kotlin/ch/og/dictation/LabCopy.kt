package ch.og.dictation

import android.text.Editable
import android.view.ActionMode
import android.widget.TextView

internal fun TextView.copySelectionInApp(copy: (String) -> Unit, mode: ActionMode?, cut: Boolean = false): Boolean {
    if (!hasSelection()) return false
    val start = minOf(selectionStart, selectionEnd)
    val end = maxOf(selectionStart, selectionEnd)
    copy(text.substring(start, end))
    if (cut) (text as Editable).delete(start, end)
    mode?.finish()
    return true
}
