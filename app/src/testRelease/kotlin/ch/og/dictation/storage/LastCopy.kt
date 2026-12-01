package ch.og.dictation.storage

import android.content.ClipboardManager
import android.content.Context

fun lastCopy(context: Context): String? =
    context.getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.text?.toString()
