package ch.og.dictation.take

enum class InsertCheck { NONE, BEFORE_CURSOR, EXTRACTED_GROWTH }

object InsertReadBack {
    const val TAIL_CHARS = 64
    const val READ_CHARS = 256

    fun check(committed: String, beforeCursor: CharSequence?, extractedBefore: Int?, extractedAfter: Int?): InsertCheck {
        val tail = normalize(committed.takeLast(TAIL_CHARS))
        if (tail.isNotEmpty() && beforeCursor != null && normalize(beforeCursor).endsWith(tail)) return InsertCheck.BEFORE_CURSOR
        if (committed.isNotEmpty() && extractedBefore != null && extractedAfter != null &&
            extractedAfter - extractedBefore == committed.length) return InsertCheck.EXTRACTED_GROWTH
        return InsertCheck.NONE
    }

    fun extractedLength(connection: EditorConnection): Int? = runCatching { connection.extractedLength() }.getOrNull()

    fun look(connection: EditorConnection, committed: String, extractedBefore: Int?): InsertCheck {
        val before = runCatching { connection.textBeforeCursor(READ_CHARS) }.getOrNull()
        val first = check(committed, before, extractedBefore, null)
        if (first != InsertCheck.NONE) return first
        return check(committed, before, extractedBefore, extractedLength(connection))
    }

    private fun normalize(text: CharSequence): String = text.replace(Regex("\\s+"), " ").trimEnd()
}
