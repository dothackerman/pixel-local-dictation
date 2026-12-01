package ch.og.dictation.ime

import ch.og.dictation.take.EditorConnection
import ch.og.dictation.take.EditorPort
import android.view.inputmethod.ExtractedTextRequest
import android.view.inputmethod.InputConnection

private class InputConnectionEditor(private val connection: InputConnection) : EditorConnection {
    override fun write(text: String): Boolean = connection.commitText(text, 1)
    override fun textBeforeCursor(chars: Int): CharSequence? = connection.getTextBeforeCursor(chars, 0)
    override fun extractedLength(): Int? =
        connection.getExtractedText(ExtractedTextRequest().apply { hintMaxChars = 100_000 }, 0)?.text?.length
    override fun equals(other: Any?) = other is InputConnectionEditor && other.connection === connection
    override fun hashCode() = System.identityHashCode(connection)
}

fun editorPort(current: () -> InputConnection?) = EditorPort { current()?.let(::InputConnectionEditor) }
