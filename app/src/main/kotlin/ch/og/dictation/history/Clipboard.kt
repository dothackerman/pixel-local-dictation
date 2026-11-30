package ch.og.dictation.history

import ch.og.dictation.R
import ch.og.dictation.wiring
import android.content.Context
import android.widget.Toast

/**
 * Puts a take's text on the clipboard as plain text (History's copy and the panel's Copy): the
 * system clipboard in release, the in-app one in the lab build (ADR-029). No sensitive-content
 * flag, by owner decision. Android confirms copies to its clipboard.
 */
fun copyTranscript(context: Context, text: String) = context.wiring.storage.clipboard.copy(text)

/** Confirms a History copy in the lab build, where Android has no clipboard write to announce. */
internal fun copyHistoryText(context: Context, text: String) {
    val clipboard = context.wiring.storage.clipboard
    clipboard.copy(text)
    if (clipboard.staysInApp) {
        Toast.makeText(context, R.string.history_lab_copy_confirmation, Toast.LENGTH_SHORT).show()
    }
}
