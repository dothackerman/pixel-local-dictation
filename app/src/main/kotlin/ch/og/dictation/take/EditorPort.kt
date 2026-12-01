package ch.og.dictation.take

interface EditorConnection {
    fun write(text: String): Boolean
    fun textBeforeCursor(chars: Int): CharSequence?
    fun extractedLength(): Int?
}

fun interface EditorPort {
    fun live(): EditorConnection?
}
