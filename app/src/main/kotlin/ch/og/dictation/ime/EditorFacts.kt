package ch.og.dictation.ime

import ch.og.dictation.take.EditorRetention
import ch.og.dictation.take.EditorRetentionPolicy
import ch.og.dictation.take.FieldIdentity
import android.view.View
import android.view.inputmethod.EditorInfo

fun retentionOf(editor: EditorInfo?): EditorRetention = EditorRetentionPolicy.classify(editor?.inputType, editor?.imeOptions ?: 0)

fun fieldIdentityOf(info: EditorInfo?): FieldIdentity? = info?.let {
    FieldIdentity(it.packageName, it.fieldId.takeIf { id -> id != View.NO_ID } ?: 0, it.inputType, it.imeOptions,
        it.hintText?.toString(), it.initialSelStart)
}
