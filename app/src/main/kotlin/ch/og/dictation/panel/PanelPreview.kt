package ch.og.dictation.panel

object PanelPreview {
    fun tail(text: String, limit: Int = 240): String {
        if (text.length <= limit) return text
        val start = text.length - limit
        var tail = text.substring(start)
        if (!text[start - 1].isWhitespace()) {
            val space = tail.indexOfFirst { it.isWhitespace() }
            if (space >= 0) tail = tail.substring(space)
        }
        return tail.trimStart()
    }
}
