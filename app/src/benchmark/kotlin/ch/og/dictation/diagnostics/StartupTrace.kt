package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.BaselineIdentity
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.TimelineEvent
import android.os.Process
import android.os.SystemClock
import java.io.File
import java.util.concurrent.Executors
import org.json.JSONObject

class StartupTrace(private val lab: File) {
    companion object {
        private val processId = OpaqueId.random()
        private val writer = Executors.newSingleThreadExecutor { Thread(it, "startup-receipts") }
    }
    private class Row(private val row: JSONObject) : LabRow {
        override fun json() = row
    }

    private val serviceId = OpaqueId.random()
    private var takeNumber = 0

    fun beginTake(modelReady: Boolean): OpaqueId {
        val id = serviceId.numbered(++takeNumber)
        event(TracePhase.PANEL_REQUESTED, id, modelReady = modelReady)
        return id
    }

    fun liveResult(takeId: OpaqueId?, identity: BaselineIdentity, result: TakeResult) = append(LabReceipt.LIVE_RESULTS) {
        JSONObject().put("protocol", "ime-candidate-live-v1").put("processId", processId.toString())
            .put("serviceId", serviceId.toString()).put("takeId", takeId?.toString()).put("identity", identity.json())
            .put("outcome", result.outcome.name).put("eventsNs", JSONObject(result.eventsNs.mapKeys { it.key.wire }))
            .put("commitAccepted", result.commitAccepted ?: JSONObject.NULL)
            .put("returnAccepted", result.returnAccepted ?: JSONObject.NULL)
    }

    fun geometry(phase: TracePhase, takeId: OpaqueId?, ns: Long, geometry: PanelGeometry) = append(LabReceipt.GEOMETRY) {
        JSONObject().put("protocol", "ime-geometry-v1")
            .put("clock", "CLOCK_MONOTONIC").put("processId", processId.toString())
            .put("serviceId", serviceId.toString()).put("takeId", takeId?.toString() ?: JSONObject.NULL).put("phase", phase.wire)
            .put("ns", ns).put("geometry", json(geometry))
    }

    private fun json(geometry: PanelGeometry) = JSONObject()
        .put("decorHeightPx", geometry.decorHeightPx)
        .put("decorTopScreenPx", geometry.decorTopScreenPx)
        .put("panelMeasuredHeightPx", geometry.panelMeasuredHeightPx ?: JSONObject.NULL)
        .put("panelHeightPx", geometry.panelHeightPx ?: JSONObject.NULL)
        .put("panelWidthPx", geometry.panelWidthPx ?: JSONObject.NULL)
        .put("panelTopWindowPx", geometry.panelTopWindowPx ?: JSONObject.NULL)
        .put("panelTopScreenPx", geometry.panelTopScreenPx ?: JSONObject.NULL)
        .put("bannerVisible", geometry.bannerVisible)
        .put("contentTopInsetsPx", geometry.contentTopInsetsPx ?: JSONObject.NULL)
        .put("visibleTopInsetsPx", geometry.visibleTopInsetsPx ?: JSONObject.NULL)
        .put("touchableInsets", geometry.touchableInsets ?: JSONObject.NULL)

    fun event(phase: TracePhase, takeId: OpaqueId? = null, ns: Long? = null,
              modelReady: Boolean? = null, uptimeMs: Long? = null) {
        val eventNs = ns ?: System.nanoTime()
        val eventUptimeMs = uptimeMs ?: if (ns == null) SystemClock.uptimeMillis() else null
        val pid = Process.myPid()
        val requestedUptimeMs = if (phase == TracePhase.SERVICE_CREATE) Process.getStartRequestedUptimeMillis() else null
        val startedUptimeMs = if (phase == TracePhase.SERVICE_CREATE) Process.getStartUptimeMillis() else null
        append(LabReceipt.STARTUP) {
            JSONObject().put("protocol", "ime-startup-v1")
                .put("clock", "CLOCK_MONOTONIC").put("processId", processId.toString()).put("pid", pid)
                .put("serviceId", serviceId.toString()).put("phase", phase.wire).put("ns", eventNs).also { row ->
                    eventUptimeMs?.let { row.put("uptimeMs", it) }
                    requestedUptimeMs?.let { row.put("processStartRequestedUptimeMs", it) }
                    startedUptimeMs?.let { row.put("processStartUptimeMs", it) }
                    takeId?.let { row.put("takeId", it.toString()) }
                    modelReady?.let { row.put("modelReadyAtPanelRequest", it) }
                }
        }
    }

    fun timing(takeId: OpaqueId?, phase: TracePhase, event: TimelineEvent) = append(LabReceipt.RECOVERY_TIMING) {
        JSONObject().put("protocol", "recovery-timing-v1").put("clock", "CLOCK_MONOTONIC")
            .put("processId", processId.toString()).put("serviceId", serviceId.toString())
            .put("takeId", takeId?.toString() ?: JSONObject.NULL).put("phase", phase.wire).put("ns", event.ns).also { row ->
                event.chunkId?.let { row.put("chunkId", it) }
                event.samples?.let { row.put("samples", it) }
                event.sampleStart?.let { row.put("sampleStart", it) }
                event.sampleEnd?.let { row.put("sampleEnd", it) }
                event.revision?.let { row.put("revision", it) }
                event.queued?.let { row.put("queued", it) }
                event.active?.let { row.put("active", it) }
            }
    }

    private fun append(receipt: LabReceipt, row: () -> JSONObject) = writer.execute {
        runCatching { Row(row()) }
            .onSuccess { LabReceipts.append(File(lab, "${receipt.file}.jsonl"), it) }
            .onFailure { Diagnostics.log(LogEvent.RECEIPT_ROW_FAILED, LogFact(LogKey.RECEIPT, receipt), failure = it) }
    }
}