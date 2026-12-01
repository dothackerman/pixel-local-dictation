package ch.og.dictation.history

import ch.og.dictation.wiring
import android.content.Context
import android.util.AttributeSet
import com.google.android.material.textview.MaterialTextView

/** History's copy in release: the system clipboard; Android confirms the copy. */
internal fun copyHistoryText(context: Context, text: String) = context.wiring.storage.clipboard.copy(text)

/** The daily History uses Android's standard text selection and clipboard. */
class HistoryTranscriptTextView(context: Context, attrs: AttributeSet?) : MaterialTextView(context, attrs)
