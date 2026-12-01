package ch.og.dictation.storage

import ch.og.dictation.wiring
import android.content.Context

fun lastCopy(context: Context): String? = context.wiring.storage.copiedText
