package ch.og.dictation.history

import ch.og.dictation.R
import ch.og.dictation.copySelectionInApp
import ch.og.dictation.wiring
import android.content.Context
import android.util.AttributeSet
import android.view.ActionMode
import android.widget.Toast
import com.google.android.material.textview.MaterialTextView

internal fun copyHistoryText(context: Context, text: String) {
    context.wiring.storage.clipboard.copy(text)
    Toast.makeText(context, R.string.history_lab_copy_confirmation, Toast.LENGTH_SHORT).show()
}

class HistoryTranscriptTextView(context: Context, attrs: AttributeSet?) : MaterialTextView(context, attrs) {
    private var selectionMode: ActionMode? = null

    override fun startActionMode(callback: ActionMode.Callback, type: Int): ActionMode? =
        super.startActionMode(callback, type).also {
            if (type == ActionMode.TYPE_FLOATING) selectionMode = it
        }

    override fun onTextContextMenuItem(id: Int): Boolean {
        if (id != android.R.id.copy) return super.onTextContextMenuItem(id)
        return copySelectionInApp({ copyHistoryText(context, it) }, selectionMode)
            .also { if (it) selectionMode = null }
    }
}
