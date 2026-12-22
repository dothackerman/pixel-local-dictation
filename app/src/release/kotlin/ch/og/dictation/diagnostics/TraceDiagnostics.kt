package ch.og.dictation.diagnostics

import ch.og.dictation.take.*
import java.io.File
import org.json.JSONObject

class RotationTrace(file: File) {
    companion object { fun probeActive() = false }
}
class StartupTrace(lab: File) {
    fun beginTake(modelReady: Boolean): String? = null
    fun event(phase: String, takeId: String? = null, ns: Long? = null, modelReady: Boolean? = null, uptimeMs: Long? = null) {}
    fun geometry(phase: String, takeId: String?, ns: Long, geometry: JSONObject) {}
}
class TraceDiagnostics(lab: Lab) : TakeDiagnostics {
    interface Lab {
        val startup: StartupTrace?
        fun beginStartupTake(): String?
        fun observeGeometry(take: String?)
        fun recordingEnabled(): Boolean
        fun saveRecording(pcm: ByteArray, result: TakeResult, recognizer: String?)
    }
    override val tracing = false
    val attachable = false
    fun attach(trace: RotationTrace) {}
    override fun event(event: RotationEvent, facts: TakeTraceFacts, flag: Boolean?, configDiff: Int?, handledConfig: Int?, retention: EditorRetention?, detail: Map<String, Any>?) {}
    override fun takeEvent(event: RotationEvent, take: Long) {}
    override fun takeOpening(): String? = null
    override fun observeGeometry(startupTake: String?) {}
    override fun takeStarting(number: Long, startupTake: String?, retentionEligible: Boolean): TakeTrace = NoTrace
    override fun startFailed(startupTake: String?) {}
    private object NoTrace : TakeTrace {
        override val savesRecording = false
        override fun event(event: RotationEvent) {}
        override fun captureStarted() {}
        override val observer: TimelineObserver? = null
        override fun finished(result: TakeResult, pcm: ByteArray, receipt: TakeReceipt) {}
    }
}
