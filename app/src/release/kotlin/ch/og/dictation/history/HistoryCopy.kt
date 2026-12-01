package ch.og.dictation.history

import ch.og.dictation.wiring
import android.content.Context
import android.util.AttributeSet
import com.google.android.material.textview.MaterialTextView

internal fun copyHistoryText(context: Context, text: String) = context.wiring.storage.clipboard.copy(text)

class HistoryTranscriptTextView(context: Context, attrs: AttributeSet?) : MaterialTextView(context, attrs)
