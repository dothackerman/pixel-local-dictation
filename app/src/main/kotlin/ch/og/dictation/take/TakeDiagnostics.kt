package ch.og.dictation.take

import ch.og.dictation.diagnostics.RotationEvent

/**
 * What the rotation trace records about the take at an event. The caller states them at the event;
 * diagnostics never read take state back.
 */
data class TakeTraceFacts(
    /** A take is active. */
    val active: Boolean,
    /** The live input session is the one the take's panel is attached to (the trace's `authority` column). */
    val liveSession: Boolean,
    /** The number of the panel view created last; null before the first. */
    val view: Long?,
    /** The number of the take started last; null before the first. */
    val take: Long?,
    /** The display rotation read for this event; null when it cannot be read. */
    val rotation: Int?,
    /** How many rotation changes were counted up to this event. */
    val rotations: Long,
)

/**
 * Take diagnostics, the one port for everything take code traces or keeps for the lab: the rotation
 * trace, the startup trace, the panel's geometry and the benchmark recording of a take. One per take
 * controller (today: per service). Every event is written on the thread that reports it, in the
 * order reported; without a trace nothing is. Release keeps none of it.
 */
interface TakeDiagnostics {
    /** A rotation trace is attached (also one closed since). */
    val tracing: Boolean

    /** An event with the take's [facts] at it. */
    fun event(
        event: RotationEvent, facts: TakeTraceFacts, flag: Boolean? = null, configDiff: Int? = null,
        handledConfig: Int? = null, retention: EditorRetention? = null, detail: Map<String, Any>? = null,
    )

    /** An event of take number [take] alone, on the trace attached now. */
    fun takeEvent(event: RotationEvent, take: Long)

    /** The terminal event of take number [take]. */
    fun terminal(outcome: TakeOutcome, take: Long) = takeEvent(when (outcome) {
        TakeOutcome.COMPLETED -> RotationEvent.TERMINAL_COMPLETED
        TakeOutcome.CANCELLED -> RotationEvent.TERMINAL_CANCELLED
        TakeOutcome.INPUT_CHANGED -> RotationEvent.TERMINAL_INPUT_CHANGED
        TakeOutcome.FAILED -> RotationEvent.TERMINAL_FAILED
        TakeOutcome.COMMIT_REJECTED -> RotationEvent.TERMINAL_COMMIT_REJECTED
    }, take)

    /** Lab build: a take is about to open; begins it in the startup trace and returns its id ([TakeController.startupTake]); null without one. */
    fun takeOpening(): String?

    /** Lab build: the panel's geometry is observed for take [startupTake] from now on. */
    fun observeGeometry(startupTake: String?)

    /**
     * Take number [number] starts, with [startupTake] its startup-trace id: its trace keeps the rotation
     * trace attached now. [retentionEligible]: its editor allows keeping its content.
     */
    fun takeStarting(number: Long, startupTake: String?, retentionEligible: Boolean): TakeTrace

    /** A take's start failed before it delivered an outcome. */
    fun startFailed(startupTake: String?)
}

/** One take's diagnostics: its capture and timeline events, its receipts and its recording; safe from any thread. */
interface TakeTrace {
    /** This take's audio is saved for benchmarks (decided at its start); the panel shows the banner. */
    val savesRecording: Boolean

    fun event(event: RotationEvent)

    /** The platform recording started. */
    fun captureStarted()

    /** The take's timeline as the traces record it; null when nothing is traced. */
    val observer: TimelineObserver?

    /** The take's outcome is in ([TakeOutput.finished]): its live result, and its recording when [savesRecording]. */
    fun finished(result: TakeResult, pcm: ByteArray, receipt: TakeReceipt)

    /** [capture] with its release and failures traced before the take hears of them. */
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
