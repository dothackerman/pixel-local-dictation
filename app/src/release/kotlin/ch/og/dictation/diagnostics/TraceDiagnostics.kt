package ch.og.dictation.diagnostics

import ch.og.dictation.take.*
import java.io.File

class RotationTrace(file: File) {
    companion object { fun probeActive() = false }
}
class StartupTrace(lab: File) {
    fun beginTake(modelReady: Boolean): OpaqueId? = null
    fun event(phase: TracePhase, takeId: OpaqueId? = null, ns: Long? = null, modelReady: Boolean? = null, uptimeMs: Long? = null) {}
    fun geometry(phase: TracePhase, takeId: OpaqueId?, ns: Long, geometry: PanelGeometry) {}
}
class TraceDiagnostics(private val lab: Lab) : TakeDiagnostics {
    interface Lab {
        val startup: StartupTrace?
        fun beginStartupTake(): OpaqueId?
        fun observeGeometry(take: OpaqueId?)
        fun collectsTakes(): Boolean
    }
    override val tracing = false
    val attachable = false
    fun attach(trace: RotationTrace) {}
    override fun event(event: RotationEvent, facts: TakeTraceFacts, flag: Boolean?, configDiff: Int?, handledConfig: Int?, retention: EditorRetention?, detail: TraceDetail?) {}
    override fun takeEvent(event: RotationEvent, take: Long) {}
    override fun takeOpening(): OpaqueId? = null
    override fun observeGeometry(startupTake: OpaqueId?) {}
    override fun collectsNextTake(retentionEligible: Boolean) = lab.collectsTakes() && retentionEligible
    override fun takeStarting(number: Long, startupTake: OpaqueId?, retentionEligible: Boolean): TakeTrace =
        NoTrace(collectsNextTake(retentionEligible))
    override fun startFailed(startupTake: OpaqueId?) {}
    private class NoTrace(override val collectsTake: Boolean) : TakeTrace {
        override fun event(event: RotationEvent) {}
        override fun captureStarted() {}
        override val observer: TimelineObserver? = null
        override fun finished(result: TakeResult, receipt: TakeReceipt) {}
    }
}
