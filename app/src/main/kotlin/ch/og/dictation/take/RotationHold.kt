package ch.og.dictation.take

internal class RotationHold(
    private val scheduler: TakeScheduler,
    private val rotations: RotationCounter,
    private val gapExpired: Runnable,
    private val panelSettled: Runnable,
    private val panelRequest: Runnable,
) {
    private var rotationsWhenVisible = 0L
    var holding = false
        private set
    var inEpisode = false
        private set
    private var authorityMoves = false
    var fieldMismatch = false
        private set
    private var mismatchFinal = false
    private var gapExpiredPosted: TakeScheduler.Cancellable? = null
    private var panelSettledPosted: TakeScheduler.Cancellable? = null
    private var panelRequestPosted: TakeScheduler.Cancellable? = null

    enum class Judgement { UNCHANGED, WITHHELD, RETURNED }

    fun identified(event: EditorEvent? = null): Boolean {
        if (rotations.changes > rotationsWhenVisible) return true
        if (!fieldMismatch) return false
        if (!mismatchFinal) return true
        return when (event) {
            EditorEvent.INPUT_VIEW_FINISH, EditorEvent.INPUT_FINISH, EditorEvent.WINDOW_HIDDEN -> holding
            else -> true
        }
    }

    fun takeStarted() {
        rotationsWhenVisible = rotations.changes
        forget()
    }

    fun judge(same: Boolean, stopWait: Boolean): Judgement = when {
        !same && !fieldMismatch -> { fieldMismatch = true; Judgement.WITHHELD }
        same && fieldMismatch && !mismatchFinal -> {
            fieldMismatch = false
            if (stopWait) authorityMoves = true
            Judgement.RETURNED
        }
        else -> Judgement.UNCHANGED
    }

    fun authorityRevoked(granted: Boolean) {
        if (granted) authorityMoves = true
    }

    val authorityReturnsWithPanel: Boolean get() = authorityMoves && !fieldMismatch

    fun stopGrantsAuthority(): Boolean {
        authorityMoves = false
        return !fieldMismatch
    }

    fun enter(): Boolean {
        panelSettledPosted?.cancel()
        if (holding) return false
        holding = true
        return true
    }

    fun startGapOnce() {
        if (inEpisode) return
        inEpisode = true
        gapExpiredPosted = scheduler.postDelayed(ROTATION_HOLD_GAP_MS, gapExpired)
    }

    fun askForPanel() {
        panelRequestPosted?.cancel()
        panelRequestPosted = scheduler.postDelayed(0, panelRequest)
    }

    fun panelReturned(): Boolean {
        if (!holding) return false
        holding = false
        return true
    }

    fun awaitSettle() {
        panelSettledPosted?.cancel()
        panelSettledPosted = scheduler.postDelayed(ROTATION_SETTLE_MS, panelSettled)
    }

    fun settle() {
        end()
        rotationsWhenVisible = rotations.changes
        if (fieldMismatch) mismatchFinal = true
        authorityMoves = false
    }

    fun end() {
        holding = false
        inEpisode = false
        gapExpiredPosted?.cancel()
        panelSettledPosted?.cancel()
    }

    fun forget() {
        end()
        fieldMismatch = false
        mismatchFinal = false
        authorityMoves = false
    }
}
