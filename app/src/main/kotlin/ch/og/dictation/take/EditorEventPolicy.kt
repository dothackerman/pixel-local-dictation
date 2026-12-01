package ch.og.dictation.take

enum class EditorEvent { INPUT_START, INPUT_VIEW_START, INPUT_VIEW_FINISH, INPUT_FINISH, WINDOW_HIDDEN, SCREEN_OFF }

enum class EditorDecision { NOTHING, REVOKE_AUTHORITY, INTERRUPT }

data class TakeFacts(
    val active: Boolean,
    val returning: Boolean,
    val sameSession: Boolean,
    val capturing: Boolean,
    val finishing: Boolean,
    val rotation: Boolean,
    val otherApp: Boolean,
)

const val ROTATION_HOLD_GAP_MS = 3_000L

const val ROTATION_SETTLE_MS = 1_000L

object EditorEventPolicy {
    fun decide(event: EditorEvent, take: TakeFacts): EditorDecision {
        if (!take.active) return EditorDecision.NOTHING
        if (event == EditorEvent.SCREEN_OFF) return EditorDecision.INTERRUPT
        if (take.returning) return EditorDecision.NOTHING
        val hold = take.rotation && (take.capturing || take.finishing)
        return when (event) {
            EditorEvent.INPUT_VIEW_START -> if (take.sameSession || hold) EditorDecision.NOTHING else EditorDecision.INTERRUPT
            EditorEvent.INPUT_START -> if (hold && !take.otherApp) EditorDecision.REVOKE_AUTHORITY else EditorDecision.INTERRUPT
            else -> if (hold) EditorDecision.REVOKE_AUTHORITY else EditorDecision.INTERRUPT
        }
    }
}
