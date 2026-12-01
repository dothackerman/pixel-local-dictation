package ch.og.dictation.panel

import ch.og.dictation.R

enum class PanelChoice { RECORDING, FINISHING }

enum class PanelPhase(val status: Int, val microphoneEnabled: Boolean, val microphoneLabel: Int) {
    OPENING(R.string.status_opening, false, R.string.status_opening),
    RECORDING(R.string.status_recording, true, R.string.stop_recording),
    PAUSED(R.string.status_paused, false, R.string.status_paused),
    FINISHING(R.string.status_finishing, false, R.string.status_finishing),
    FINISHING_CHOICE(R.string.status_finishing_choice, false, R.string.status_finishing),
    STOPPING(R.string.status_stopping_recording, false, R.string.status_stopping_recording),
    RELEASE_FAILED(R.string.status_release_failed, true, R.string.retry_release),
    IDLE(R.string.status_idle, true, R.string.start_recording),
    NO_PERMISSION(R.string.status_no_permission, false, R.string.status_no_permission),
    FAILED(R.string.status_failed, true, R.string.retry_recording),
    NOT_INSERTED(R.string.status_unable_insert, true, R.string.start_recording);

    val offersNewTake: Boolean get() = this == IDLE || this == NOT_INSERTED
}

data class HeldPanel(
    val inHistory: Boolean,
    val warned: Boolean = false,
    val unconfirmed: Boolean = false,
) {
    val status: Int get() = when {
        warned -> R.string.status_back_warning
        unconfirmed -> R.string.status_unconfirmed
        inHistory -> R.string.status_unable_history
        else -> R.string.status_unable_unsaved
    }
}

data class PanelState(
    val phase: PanelPhase = PanelPhase.OPENING,
    val choice: PanelChoice? = null,
    val running: Boolean = false,
    val finishing: Boolean = false,
    val held: HeldPanel? = null,
    val awaitingOutcome: Boolean = false,
    val preview: String = "",
    val privateField: Boolean = false,
    val banner: Boolean = false,
    val ringLive: Boolean = false,
)

data class PanelFrame(
    val choice: PanelChoice? = null,
    val preparing: Boolean = false,
    val stopGlyph: Boolean = false,
    val unableToInsert: Boolean = false,
    val held: Boolean = false,
    val uncertain: Boolean = false,
    val backLabel: Int = R.string.back_to_keyboard,
    val status: Int = R.string.status_opening,
    val microphoneEnabled: Boolean = false,
    val microphoneLabel: Int = R.string.status_opening,
    val preview: String = "",
    val notice: Int? = null,
    val banner: Boolean = false,
    val ringLive: Boolean = false,
)

fun panelFrame(state: PanelState): PanelFrame {
    val open = state.choice
    val running = state.running
    val held = state.held
    val waits = state.awaitingOutcome && state.phase.offersNewTake
    return PanelFrame(
        choice = open,
        preparing = running && state.finishing && open == null,
        stopGlyph = running && !state.finishing,
        unableToInsert = state.phase == PanelPhase.NOT_INSERTED,
        held = held != null,
        uncertain = held?.unconfirmed == true,
        backLabel = when {
            open == PanelChoice.RECORDING -> R.string.continue_recording
            open == PanelChoice.FINISHING -> R.string.keep_finishing
            held?.warned == true -> R.string.back_discard_text
            running && state.finishing -> R.string.back_hold_and_choose
            running -> R.string.discard_recording
            else -> R.string.back_to_keyboard
        },
        status = held?.status ?: state.phase.status,
        microphoneEnabled = state.phase.microphoneEnabled && !waits,
        microphoneLabel = if (waits) R.string.status_stopping_recording else state.phase.microphoneLabel,
        preview = state.preview,
        notice = if (state.privateField) R.string.retention_field_off else null,
        banner = state.banner,
        ringLive = state.ringLive,
    )
}
