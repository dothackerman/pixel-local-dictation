package ch.og.dictation.history

import ch.og.dictation.wiring
import android.content.Context
import android.util.AttributeSet
import android.view.ActionMode
import com.google.android.material.textview.MaterialTextView

/** Keeps Android's text selection while routing the lab's selection Copy through Storage. */
class HistoryTranscriptTextView(context: Context, attrs: AttributeSet?) : MaterialTextView(context, attrs) {
    private var selectionMode: ActionMode? = null

    override fun startActionMode(callback: ActionMode.Callback, type: Int): ActionMode? =
        super.startActionMode(callback, type).also {
            if (type == ActionMode.TYPE_FLOATING) selectionMode = it
        }

    override fun onTextContextMenuItem(id: Int): Boolean {
        if (id != android.R.id.copy || !context.wiring.storage.clipboard.staysInApp) {
            return super.onTextContextMenuItem(id)
        }
        if (!hasSelection()) return false
        val start = minOf(selectionStart, selectionEnd)
        val end = maxOf(selectionStart, selectionEnd)
        copyHistoryText(context, text.substring(start, end))
        selectionMode?.finish()
        selectionMode = null
        return true
    }
}
