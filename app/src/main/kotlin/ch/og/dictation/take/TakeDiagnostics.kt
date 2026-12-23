package ch.og.dictation.take

import ch.og.dictation.diagnostics.OpaqueId
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.diagnostics.TraceDetail

data class TakeTraceFacts(
    val active: Boolean,
    val liveSession: Boolean,
    val view: Long?,
    val take: Long?,
    val rotation: Int?,
    val rotations: Long,
)

interface TakeDiagnostics {
    val tracing: Boolean

    fun event(
        event: RotationEvent, facts: TakeTraceFacts, flag: Boolean? = null, configDiff: Int? = null,
        handledConfig: Int? = null, retention: EditorRetention? = null, detail: TraceDetail? = null,
    )

    fun takeEvent(event: RotationEvent, take: Long)

    fun terminal(outcome: TakeOutcome, take: Long) = takeEvent(when (outcome) {
        TakeOutcome.COMPLETED -> RotationEvent.TERMINAL_COMPLETED
        TakeOutcome.CANCELLED -> RotationEvent.TERMINAL_CANCELLED
        TakeOutcome.INPUT_CHANGED -> RotationEvent.TERMINAL_INPUT_CHANGED
        TakeOutcome.FAILED -> RotationEvent.TERMINAL_FAILED
        TakeOutcome.COMMIT_REJECTED -> RotationEvent.TERMINAL_COMMIT_REJECTED
    }, take)

    fun takeOpening(): OpaqueId?

    fun observeGeometry(startupTake: OpaqueId?)

    fun collectsNextTake(retentionEligible: Boolean): Boolean
    fun takeStarting(number: Long, startupTake: OpaqueId?, retentionEligible: Boolean): TakeTrace

    fun startFailed(startupTake: OpaqueId?)
}

interface TakeTrace {
    val collectsTake: Boolean

    fun event(event: RotationEvent)

    fun captureStarted()

    val observer: TimelineObserver?

    fun finished(result: TakeResult, receipt: TakeReceipt)

    fun traced(capture: TakeCapture): TakeCapture = object : TakeCapture {
        override fun start(accept: (FloatArray) -> Unit) {
            try { capture.start(accept) }
            catch (failure: Throwable) {
                event(RotationEvent.CAPTURE_FAILED)
                throw failure
            }
        }
        override fun stop(done: (Result<ByteArray>) -> Unit) {
            capture.stop { result ->
                event(if (result.isFailure) RotationEvent.CAPTURE_FAILED else RotationEvent.CAPTURE_RELEASED)
                done(result)
            }
        }
        override fun cancel(done: () -> Unit) {
            capture.cancel {
                event(RotationEvent.CAPTURE_RELEASED)
                done()
            }
        }
        override fun pause() = capture.pause()
        override fun resume() = capture.resume()
        override fun cancelWithResult(done: (Result<Unit>) -> Unit) {
            capture.cancelWithResult { result ->
                event(if (result.isSuccess) RotationEvent.CAPTURE_RELEASED else RotationEvent.CAPTURE_FAILED)
                done(result)
            }
        }
    }
}
