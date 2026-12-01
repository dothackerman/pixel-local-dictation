package ch.og.dictation

import ch.og.dictation.audio.MicrophoneCapture
import ch.og.dictation.audio.Recorder
import ch.og.dictation.diagnostics.LiveReceipt
import ch.og.dictation.history.HistoryStore
import ch.og.dictation.history.HistoryTakeOutput
import ch.og.dictation.recognition.Engine
import ch.og.dictation.take.OpenedTake
import ch.og.dictation.take.TakeReceipt
import ch.og.dictation.take.TakeStart
import ch.og.dictation.take.attachHistory
import java.util.concurrent.Executor

/**
 * Opens one take ([ch.og.dictation.take.TakeOpener]): its microphone capture on [recorder], traced,
 * and its session from [engine] with History in [store] (its I/O on [io]) attached before the session
 * starts. The service's opener and the take controller's tests share it.
 */
fun openTake(start: TakeStart, recorder: Recorder, engine: Engine, store: () -> HistoryStore, io: Executor): OpenedTake {
    val microphone = MicrophoneCapture(onStarted = start.onStarted, feedback = start.feedback,
        onInterrupted = start.onInterrupted, recorder = recorder)
    val capture = start.trace.traced(microphone)
    val observer = start.trace.observer
    var history: HistoryTakeOutput? = null
    var receipt: TakeReceipt = TakeReceipt.None
    val session = engine.openTake { runtime, live ->
        val attached = attachHistory(start.output, store, io, start.executor, observer, start.notice)
        history = attached
        receipt = LiveReceipt(live)
        runtime.open(capture, attached, start.executor, observer, retentionEligible = start.retentionEligible).also { it.start() }
    }
    microphone.setReleaseRetry { session.retryCaptureRelease() }
    return OpenedTake(session, checkNotNull(history), receipt)
}
