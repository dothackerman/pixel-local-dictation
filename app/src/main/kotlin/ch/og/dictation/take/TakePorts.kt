package ch.og.dictation.take

import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.HistoryStore
import ch.og.dictation.history.HistoryTakeOutput
import ch.og.dictation.panel.PanelFrame
import java.util.concurrent.Executor

/**
 * The take host: what the take controller asks of the input method, synchronously on the main
 * thread. The six effects, and three facts the controller reads at the moment it decides.
 */
interface TakeHost {
    /** Shows [frame] on the current panel, if there is one; [feedback] drives the live ring. */
    fun show(frame: PanelFrame, feedback: RecordingFeedback?)
    /** Hands back to the previous keyboard; false when there is none (the panel hides instead). */
    fun returnToKeyboard(): Boolean
    /** Asks Android to show the input method's own panel. */
    fun requestPanel()
    /** Puts [text] on the clipboard. */
    fun copy(text: String)
    /** Opens the microphone permission prompt. */
    fun askPermission()
    /** A History warning, shown on the History page only. */
    fun historyNotice(notice: HistoryNotice)

    fun hasMicPermission(): Boolean
    /** Android silenced this app's capture (a client whose window is hidden). */
    fun captureSilenced(): Boolean
    /** The identity of the field the input is bound to now; null without an editor. */
    fun currentField(): FieldIdentity?
}

/**
 * The take scheduler: the take's one thread (the IME main thread, ADR-010). No clock: a delay is
 * only ever handed over. [executor] is the one FIFO queue the take session's and History's
 * deliveries share with [post].
 */
interface TakeScheduler {
    fun interface Cancellable { fun cancel() }

    /** Runs [action] on the take's thread after what is queued now; safe from any thread. */
    fun post(action: Runnable)
    /** Runs [action] on the take's thread after [delayMs], in order with [post] at 0; cancelled, it never runs. */
    fun postDelayed(delayMs: Long, action: Runnable): Cancellable
    val executor: Executor
    /** Throws unless called on the take's thread; [what] names the work. */
    fun checkThread(what: String)
}

/**
 * The take opener: opens one take from what it is built from, read once at its start (a take keeps
 * what it started with): its microphone capture on a fresh recorder, traced by [TakeStart.trace],
 * and its session from the Engine with History between it and [TakeStart.output] ([attachHistory]).
 */
fun interface TakeOpener {
    fun open(start: TakeStart): OpenedTake
}

/** What the controller gives a take to open. */
class TakeStart(
    /** The take's record: every callback of the take arrives on it. */
    val output: TakeOutput,
    /** The take's trace: wraps its capture and observes its timeline. */
    val trace: TakeTrace,
    /** The take's live loudness. */
    val feedback: RecordingFeedback,
    /** The platform recording started; on the capture's thread. */
    val onStarted: () -> Unit,
    /** The capture ended by itself; on the capture's thread. */
    val onInterrupted: () -> Unit,
    /** The take scheduler's FIFO executor: the session and History deliver on it. */
    val executor: Executor,
    val retentionEligible: Boolean,
    /** A History warning of this take. */
    val notice: (HistoryNotice) -> Unit,
)

/** One opened and started take. */
class OpenedTake(
    val session: TakeSession,
    /** The History side of the take: a late pass of the read-back corrects its delivery receipt. */
    val history: HistoryTakeOutput,
    /** Lab build: the take's live receipt, handed to its trace when its outcome is in. */
    val receipt: TakeReceipt,
)

/** The lab build's live receipt of one take, pinned when it opened; take code passes it on unread. */
interface TakeReceipt {
    /** No receipt (release, or the historical control). */
    object None : TakeReceipt
}

/** The History side of a take, with its warnings as History notices; the one place they are mapped. */
fun attachHistory(
    output: TakeOutput, store: () -> HistoryStore, io: Executor, delivery: Executor, observer: TimelineObserver?,
    notice: (HistoryNotice) -> Unit,
) = HistoryTakeOutput(output, store, io,
    { notice(HistoryNotice.SAVE) }, delivery = delivery,
    onDeleteFailure = { notice(HistoryNotice.DELETE) },
    onReceiptFailure = { notice(HistoryNotice.RECEIPT) },
    onTakeFailure = { hasPrefix -> if (hasPrefix) notice(HistoryNotice.INCOMPLETE) },
    timeline = observer)

/** Ownership of the one microphone, shared by every service of the process; the explicit-start rule. */
interface TakeMicrophone {
    /** Ownership now, read at once. */
    fun state(): MicrophoneState
    /** Retries a failed release of the capture that owns it. */
    fun retryRelease()
    /** A panel shown again starts no take by itself until [acceptExplicitStart]. */
    fun requireExplicitStart()
    fun acceptExplicitStart()
}

/** [occupied]: a capture owns the microphone; [releaseFailed]: its release failed. */
data class MicrophoneState(val occupied: Boolean, val releaseFailed: Boolean, val explicitStartRequired: Boolean)

/** Rotation counting, which stays with the service: it sees the display and its own configuration. */
interface RotationCounter {
    /** Reads the display rotation now and counts a change; null when it cannot be read. */
    fun observe(): Int?
    /** How many rotation changes were counted so far. */
    val changes: Long
    /** The number of the panel view created last; null before the first. */
    val view: Long?
}

/** The take's log lines; never text of a take. */
interface TakeLog {
    fun info(message: String)
    fun warn(message: String)
    fun error(message: String)
}
