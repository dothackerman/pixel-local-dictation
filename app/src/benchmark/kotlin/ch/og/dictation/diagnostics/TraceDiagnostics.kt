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
        fun beginStartupTake(): String?
        fun observeGeometry(take: String?)
        fun recordingEnabled(): Boolean
        fun saveRecording(pcm: ByteArray, result: TakeResult, recognizer: String?)
    }

    @Volatile private var rotation: RotationTrace? = null

    override val tracing: Boolean get() = rotation != null

    val attachable: Boolean get() = rotation?.closed != false

    fun attach(trace: RotationTrace) { rotation = trace }

    override fun event(
        event: RotationEvent, facts: TakeTraceFacts, flag: Boolean?, configDiff: Int?,
        handledConfig: Int?, retention: EditorRetention?, detail: Map<String, Any>?,
    ) {
        rotation?.event(event, facts.active, facts.liveSession, flag, facts.view, facts.take, facts.rotation, facts.rotations,
            configDiff, handledConfig, retention, detail)
    }

    override fun takeEvent(event: RotationEvent, take: Long) { rotation?.event(event, take = take) }

    override fun takeOpening(): String? = lab.beginStartupTake()

    override fun observeGeometry(startupTake: String?) = lab.observeGeometry(startupTake)

    override fun takeStarting(number: Long, startupTake: String?, retentionEligible: Boolean): TakeTrace {
        val saves = !RotationTrace.probeActive() && lab.recordingEnabled() && retentionEligible
        return Trace(rotation, lab, number, startupTake, saves)
    }

    override fun startFailed(startupTake: String?) { lab.startup?.event("recordingFailed", startupTake) }

    private class Trace(
        private val rotation: RotationTrace?, private val lab: Lab,
        private val take: Long, private val startupTake: String?, override val savesRecording: Boolean,
    ) : TakeTrace {
        private val startup = lab.startup

        override fun event(event: RotationEvent) { rotation?.event(event, take = take) }

        override fun captureStarted() {
            event(RotationEvent.CAPTURE_STARTED)
            startup?.event("recordingStarted", startupTake)
        }

        override fun finished(result: TakeResult, pcm: ByteArray, receipt: TakeReceipt) {
            (receipt as? LiveReceipt)?.read?.invoke()?.let { lab.startup?.liveResult(startupTake, it, result) }
            if (savesRecording && !result.interrupted && !RotationTrace.probeActive()) lab.saveRecording(pcm, result, receipt.recognizer)
        }

        override val observer: TimelineObserver? = if (startup == null && rotation == null) null else TimelineObserver { timed ->
            val rotationEvent = when (timed.phase) {
                "stopRequested" -> RotationEvent.STOP_REQUESTED
                "captureStopped" -> RotationEvent.CAPTURE_STOPPED
                "finalReady" -> RotationEvent.FINAL_READY
                "takeEnded" -> RotationEvent.TAKE_ENDED
                else -> null
            }
            if (rotationEvent != null) event(rotationEvent)
            if (timed.phase == "chunkRecognized") timed.sampleStart?.let { start ->
                rotation?.event(RotationEvent.CHUNK_RECOGNIZED, take = take, detail = mapOf("sampleStart" to start))
            }
            if (timed.phase in startupPhases) startup?.event(timed.phase, startupTake, timed.ns)
            if (timed.phase in timingPhases) startup?.timing(startupTake, timed)
        }

        private companion object {
            val startupPhases = setOf("captureStart", "firstAudio", "takeEnded")
            val timingPhases = setOf("scenario", "captureStart", "captureSampleAnchor", "captureStopAnchor", "chunkReady", "chunkEnqueue",
                "chunkWorkerStart", "chunkWorkerEnd", "checkpointQueued", "checkpointDurable", "checkpointFailed",
                "stopRequested", "producerStop", "captureStopped", "finishCall", "finishEnqueue",
                "finishWorkerStart", "finishWorkerEnd", "finalReady", "commitAccepted", "commitRejected",
                "returnRequested", "takeEnded")
        }
    }
}
