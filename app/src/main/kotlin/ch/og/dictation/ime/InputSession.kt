package ch.og.dictation.ime

/**
 * Identifies the input session a recording belongs to, so text is only ever
 * committed to the field that started it. Main thread only.
 */
class InputSession {
    private var current = 0L
    private var live = false

    /**
     * onStartInput, restart or not: a browser reports a move between two fields of one page as
     * a restart with identical attributes (2026-10-10), so every input start is a new session.
     */
    fun start() = open()

    /** onStartInputView: the panel may reappear without a new onStartInput after it was hidden. */
    fun resume() {
        if (!live) open()
    }

    /** onFinishInputView / onFinishInput: nothing captured before this may be committed. */
    fun invalidate() { live = false }

    /** Token for work starting now, or null when no session is live. */
    fun token(): Long? = if (live) current else null

    fun matches(token: Long?): Boolean = live && token == current

    private fun open() { current++; live = true }
}

/** One write of a take's [text] into the input session [token] names; [allowed] is checked before and after the read. */
class Insertion(
    val session: InputSession, val token: Long?, val text: String, val allowed: () -> Boolean = { true },
    /** See [commitToInput]. */
    val requireLive: Boolean = false,
)

/**
 * The editor as one write sees it: the [connection] the write starts on, the [current] one, the
 * read of the text [before] the cursor and the [write]; [refused] runs when a dead connection is refused.
 */
class EditorAccess<C : Any>(
    val connection: C?, val current: () -> C?, val before: (C) -> CharSequence?, val write: (C, String) -> Boolean,
    val refused: () -> Unit = {},
)

/**
 * Null means no editor call was made; callbacks may synchronously invalidate the input.
 * [Insertion.requireLive]: a null read means the editor deactivated this connection (it answers reads with
 * null and drops writes while reporting success), so nothing is written, [EditorAccess.refused] runs and the
 * result is false. Only for takes that went through a rotation hold: some healthy editors also
 * answer a valid read with null.
 */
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
