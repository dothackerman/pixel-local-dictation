package ch.og.dictation.ime

class InputSession {
    private var current = 0L
    private var live = false

    fun start() = open()

    fun resume() {
        if (!live) open()
    }

    fun invalidate() { live = false }

    fun token(): Long? = if (live) current else null

    fun matches(token: Long?): Boolean = live && token == current

    private fun open() { current++; live = true }
}

class Insertion(
    val session: InputSession, val token: Long?, val text: String, val allowed: () -> Boolean = { true },
    val requireLive: Boolean = false,
)

class EditorAccess<C : Any>(
    val connection: C?, val current: () -> C?, val before: (C) -> CharSequence?, val write: (C, String) -> Boolean,
    val refused: () -> Unit = {},
)

fun <C : Any> commitToInput(insertion: Insertion, editor: EditorAccess<C>): Boolean? {
    val session = insertion.session
    val token = insertion.token
    val allowed = insertion.allowed
    val connection = editor.connection
    if (!allowed() || !session.matches(token) || connection == null) return null
    val preceding = editor.before(connection)
    val currentConnection = editor.current()
    if (!allowed() || !session.matches(token) || currentConnection != connection) return null
    if (insertion.requireLive && preceding == null) { editor.refused(); return false }
    val lead = if (!preceding.isNullOrEmpty() && !preceding[0].isWhitespace()) " " else ""
    return editor.write(connection, lead + insertion.text)
}
