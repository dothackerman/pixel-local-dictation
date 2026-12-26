package ch.og.dictation.diagnostics

import ch.og.dictation.take.EditorRetention
import ch.og.dictation.take.TakeDiagnostics
import ch.og.dictation.take.TakeReceipt
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.TakeTrace
import ch.og.dictation.take.TakeTraceFacts
import ch.og.dictation.take.TimelineObserver
import org.json.JSONObject

class TraceDiagnostics(private val lab: Lab) : TakeDiagnostics {
    interface Lab {
        val startup: StartupTrace?
        fun beginStartupTake(): OpaqueId?
        fun observeGeometry(take: OpaqueId?)
        fun collectsTakes(): Boolean
    }

    @Volatile private var rotation: RotationTrace? = null

    override val tracing: Boolean get() = rotation != null

    val attachable: Boolean get() = rotation?.closed != false

    fun attach(trace: RotationTrace) { rotation = trace }

    override fun event(
        event: RotationEvent, facts: TakeTraceFacts, flag: Boolean?, configDiff: Int?,
        handledConfig: Int?, retention: EditorRetention?, detail: TraceDetail?,
    ) {
        rotation?.event(event, facts.active, facts.liveSession, flag, facts.view, facts.take, facts.rotation, facts.rotations,
            configDiff, handledConfig, retention, detail)
    }

    override fun takeEvent(event: RotationEvent, take: Long) { rotation?.event(event, take = take) }

    override fun takeOpening(): OpaqueId? = lab.beginStartupTake()

    override fun observeGeometry(startupTake: OpaqueId?) = lab.observeGeometry(startupTake)

    override fun collectsNextTake(retentionEligible: Boolean) =
        !RotationTrace.probeActive() && lab.collectsTakes() && retentionEligible

    override fun takeStarting(number: Long, startupTake: OpaqueId?, retentionEligible: Boolean): TakeTrace =
        Trace(rotation, lab, number, startupTake, collectsNextTake(retentionEligible))

    override fun startFailed(startupTake: OpaqueId?) { lab.startup?.event(TracePhase.RECORDING_FAILED, startupTake) }

    private class Trace(
        private val rotation: RotationTrace?, private val lab: Lab,
        private val take: Long, private val startupTake: OpaqueId?, private val collects: Boolean,
    ) : TakeTrace {
        private val startup = lab.startup

        override val collectsTake: Boolean get() = collects && !RotationTrace.probeActive()

        override fun event(event: RotationEvent) { rotation?.event(event, take = take) }

        override fun captureStarted() {
            event(RotationEvent.CAPTURE_STARTED)
            startup?.event(TracePhase.RECORDING_STARTED, startupTake)
        }

        override fun finished(result: TakeResult, receipt: TakeReceipt) {
            (receipt as? LiveReceipt)?.read()?.let { lab.startup?.liveResult(startupTake, it, result) }
        }

        override val observer: TimelineObserver? = if (startup == null && rotation == null) null else TimelineObserver { timed ->
            val rotationEvent = when (timed.phase) {
                TracePhase.STOP_REQUESTED -> RotationEvent.STOP_REQUESTED
                TracePhase.CAPTURE_STOPPED -> RotationEvent.CAPTURE_STOPPED
                TracePhase.FINAL_READY -> RotationEvent.FINAL_READY
                TracePhase.TAKE_ENDED -> RotationEvent.TAKE_ENDED
                else -> null
            }
            if (rotationEvent != null) event(rotationEvent)
            if (timed.phase == TracePhase.CHUNK_RECOGNIZED) timed.sampleStart?.let { start ->
                rotation?.event(RotationEvent.CHUNK_RECOGNIZED, take = take, detail = TraceDetail.ChunkRecognized(start))
            }
            if (timed.phase in startupPhases) startup?.event(timed.phase, startupTake, timed.ns)
            if (timed.phase in timingPhases) startup?.timing(startupTake, timed.phase, timed)
        }

        private companion object {
            val startupPhases = setOf(TracePhase.CAPTURE_START, TracePhase.FIRST_AUDIO, TracePhase.TAKE_ENDED)
            val timingPhases = setOf(TracePhase.CAPTURE_START, TracePhase.CAPTURE_SAMPLE_ANCHOR,
                TracePhase.CAPTURE_STOP_ANCHOR, TracePhase.CHUNK_READY, TracePhase.CHUNK_ENQUEUE,
                TracePhase.CHUNK_WORKER_START, TracePhase.CHUNK_WORKER_END, TracePhase.CHECKPOINT_QUEUED,
                TracePhase.CHECKPOINT_DURABLE, TracePhase.CHECKPOINT_FAILED, TracePhase.STOP_REQUESTED, TracePhase.PRODUCER_STOP,
                TracePhase.CAPTURE_STOPPED, TracePhase.FINISH_CALL, TracePhase.FINISH_ENQUEUE, TracePhase.FINISH_WORKER_START,
                TracePhase.FINISH_WORKER_END, TracePhase.FINAL_READY, TracePhase.COMMIT_ACCEPTED, TracePhase.COMMIT_REJECTED,
                TracePhase.RETURN_REQUESTED, TracePhase.TAKE_ENDED)
        }
    }
}