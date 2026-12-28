package ch.og.dictation.take

import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.collectedtake.CollectedTakes
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.HistoryStore
import ch.og.dictation.history.HistoryTakeOutput
import ch.og.dictation.panel.PanelFrame
import ch.og.dictation.takerecord.ConfigurationLabel
import ch.og.dictation.takerecord.TakeRecords
import java.util.concurrent.Executor

interface TakeHost {
    fun show(frame: PanelFrame, feedback: RecordingFeedback?)
    fun returnToKeyboard(): Boolean
    fun requestPanel()
    fun copy(text: String)
    fun askPermission()
    fun historyNotice(notice: HistoryNotice)

    fun hasMicPermission(): Boolean
    fun captureSilenced(): Boolean
    fun currentField(): FieldIdentity?
}

interface TakeScheduler {
    fun interface Cancellable { fun cancel() }

    fun post(action: Runnable)
    fun postDelayed(delayMs: Long, action: Runnable): Cancellable
    val executor: Executor
    fun checkThread()
}

fun interface TakeOpener {
    fun open(start: TakeStart): OpenedTake
}

class TakeStart(
    val output: TakeOutput,
    val trace: TakeTrace,
    val feedback: RecordingFeedback,
    val onStarted: () -> Unit,
    val onInterrupted: () -> Unit,
    val executor: Executor,
    val retentionEligible: Boolean,
    val notice: (HistoryNotice) -> Unit,
)

class OpenedTake(
    val session: TakeSession,
    val history: HistoryTakeOutput,
    val receipt: TakeReceipt,
    val records: TakeRecords,
    val collected: CollectedTakes,
)

interface TakeReceipt {
    val configuration: ConfigurationLabel?

    val recognizerLabel: String? get() = configuration?.recorded

    object None : TakeReceipt { override val configuration: ConfigurationLabel? = null }
}

fun attachHistory(
    output: TakeOutput, store: () -> HistoryStore, io: Executor, delivery: Executor, observer: TimelineObserver?,
    notice: (HistoryNotice) -> Unit,
) = HistoryTakeOutput(output, store, io,
    { notice(HistoryNotice.SAVE) }, delivery = delivery,
    onDeleteFailure = { notice(HistoryNotice.DELETE) },
    onReceiptFailure = { notice(HistoryNotice.RECEIPT) },
    onTakeFailure = { hasPrefix -> if (hasPrefix) notice(HistoryNotice.INCOMPLETE) },
    timeline = observer)

interface TakeMicrophone {
    fun state(): MicrophoneState
    fun retryRelease()
    fun requireExplicitStart()
    fun acceptExplicitStart()
}

data class MicrophoneState(val occupied: Boolean, val releaseFailed: Boolean, val explicitStartRequired: Boolean)

interface RotationCounter {
    fun observe(): Int?
    val changes: Long
    val view: Long?
}

interface TakeLog {
    fun record(event: LogEvent, failure: Throwable? = null)
}
