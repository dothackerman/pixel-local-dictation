package ch.og.dictation.diagnostics

import ch.og.dictation.take.EditorRetention
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import org.json.JSONObject

class RotationTrace(private val file: File, private val maxBytes: Long = LabReceipts.MAX_BYTES) {
    companion object {
        private val process = UUID.randomUUID().toString()
        private val services = AtomicLong()
        private val traces = mutableListOf<RotationTrace>()
        private val probeLock = Object()
        private var deadline = 0L
        private var viewStarted = false
        private var viewFinished = false
        private var captureStarted = false
        private var invalid = false
        private var probeCase = "unspecified"
        private var probeRun = "unspecified"
        private var recordRecognition = false
        private val acquired = mutableSetOf<Pair<Long, Long>>()
        private val pending = mutableSetOf<Pair<Long, Long>>()
        private val released = mutableSetOf<Pair<Long, Long>>()
        private val terminal = mutableSetOf<Pair<Long, Long>>()

        val allowedCases = setOf("signal-capture-rotation", "signal-finishing-rotation", "app-capture-rotation", "app-finishing-rotation",
            "app-restart", "app-focus", "app-hide", "app-lock", "signal-controls",
            "self-keep-capture", "self-keep-finishing", "self-hidden-capture", "self-hidden-finishing",
            "signal-cancel-recording", "signal-cancel-finishing",
            "demo52-keep", "demo52-hidden", "demo52-signal-hide", "demo52-signal-detach",
            "demo52-signal-non-editor", "demo52-signal-other-field", "demo52-signal-non-editor-refocus",
            "demo53-hidden-before-decode", "demo53-keep-before-decode", "demo53-hidden-before-save",
            "demo53-hidden-after-commit", "demo53-hidden-recording-choice",
            "demo53-hidden-finishing-choice-before-decode", "demo53-hidden-finishing-choice-after-save")

        fun beginProbe(
            caseName: String, runId: String = UUID.randomUUID().toString(), minutes: Long = 6,
            recordRecognition: Boolean = false,
        ) {
            require(caseName in allowedCases)
            require(minutes in 1..15)
            require(runId.matches(Regex("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")))
            synchronized(probeLock) {
                check(deadline == 0L || System.nanoTime() >= deadline) { "probe already active" }
                deadline = 0L
            }
            closeTraces()
            synchronized(probeLock) {
                deadline = System.nanoTime() + minutes * 60 * 1_000_000_000
                viewStarted = false
                viewFinished = false
                captureStarted = false
                invalid = false
                probeCase = caseName
                probeRun = runId
                this.recordRecognition = recordRecognition
                acquired.clear()
                pending.clear()
                released.clear()
                terminal.clear()
            }
        }

        fun probeActive(): Boolean = synchronized(probeLock) {
            deadline != 0L && System.nanoTime() < deadline
        }

        private fun observe(service: Long, event: RotationEvent, take: Long?, active: Boolean?) = synchronized(probeLock) {
            if (deadline == 0L) return@synchronized
            when (event) {
                RotationEvent.INPUT_VIEW_START -> { viewStarted = true; viewFinished = false }
                RotationEvent.INPUT_VIEW_FINISH_DONE -> viewFinished = true
                RotationEvent.SERVICE_ATTACH -> if (active == true) invalid = true
                RotationEvent.CAPTURE_START -> if (take != null) pending.add(service to take)
                RotationEvent.CAPTURE_STARTED -> if (take != null && service to take in pending) { captureStarted = true; acquired.add(service to take) }
                RotationEvent.CAPTURE_FAILED -> invalid = true
                RotationEvent.TERMINAL_COMPLETED, RotationEvent.TERMINAL_CANCELLED,
                RotationEvent.TERMINAL_INPUT_CHANGED, RotationEvent.TERMINAL_FAILED,
                RotationEvent.TERMINAL_COMMIT_REJECTED -> if (take != null) terminal.add(service to take)
                RotationEvent.CAPTURE_RELEASED -> if (take != null) released.add(service to take)
                RotationEvent.CAPTURE_NOT_ACQUIRED -> {
                    invalid = true
                    if (take != null) released.add(service to take)
                }
                else -> Unit
            }
            if (take != null && service to take in terminal && service to take in released) {
                if (service to take !in acquired) invalid = true
                pending.remove(service to take)
            }
            probeLock.notifyAll()
        }

        fun finishProbe(timeoutMs: Long): Boolean {
            val end = System.nanoTime() + timeoutMs.coerceAtLeast(0) * 1_000_000
            synchronized(probeLock) {
                while (deadline != 0L && System.nanoTime() < deadline &&
                    !(viewStarted && viewFinished && captureStarted && pending.isEmpty()) && !invalid) {
                    val remaining = minOf(end, deadline) - System.nanoTime()
                    if (remaining <= 0) return false
                    probeLock.wait((remaining / 1_000_000).coerceAtLeast(1))
                }
                if (invalid || deadline == 0L || System.nanoTime() >= deadline) return false
                deadline = 0L
            }
            return closeTraces()
        }

        fun abortProbe() {
            synchronized(probeLock) { deadline = 0L; probeLock.notifyAll() }
            closeTraces()
        }

        private fun closeTraces(): Boolean {
            val current = synchronized(traces) { traces.toList().also { traces.clear() } }
            return current.isNotEmpty() && current.map { it.close() }.all { it }
        }
        private val writer = Executors.newSingleThreadExecutor { Thread(it, "rotation-trace").apply { isDaemon = true } }
    }
    private val service = services.incrementAndGet()
    private val probeScoped = probeActive()
    private val recordsRecognition = synchronized(probeLock) { probeScoped && recordRecognition }
    private var sequence = 0L
    @Volatile private var failed = false
    @Volatile var closed = false
        private set

    init { synchronized(traces) { traces.add(this) } }

    @Synchronized fun event(event: RotationEvent, active: Boolean? = null,
                            authority: Boolean? = null, flag: Boolean? = null,
                            view: Long? = null, take: Long? = null,
                            rotation: Int? = null, rotations: Long? = null,
                            configDiff: Int? = null, handledConfig: Int? = null,
                            retention: EditorRetention? = null, detail: TraceDetail? = null) {
        if (closed || (probeScoped && !probeActive())) return
        if (event == RotationEvent.CHUNK_RECOGNIZED && !recordsRecognition) return
        observe(service, event, take, active)
        val row = JSONObject().put("protocol", "ime-rotation-v1").put("process", process)
            .put("service", service).put("sequence", ++sequence).put("ns", System.nanoTime())
            .put("event", event.name)
        if (probeScoped) synchronized(probeLock) {
            row.put("case", probeCase).put("run", probeRun)
        }
        active?.let { row.put("active", it) }
        authority?.let { row.put("authority", it) }
        flag?.let { row.put("flag", it) }
        view?.let { row.put("view", it) }
        take?.let { row.put("take", it) }
        rotation?.let { row.put("rotation", it) }
        rotations?.let { row.put("rotations", it) }
        configDiff?.let { row.put("configDiff", it) }
        handledConfig?.let { row.put("handledConfig", it) }
        retention?.let { row.put("retention", it.name) }
        when (detail) {
            is TraceDetail.FieldJudged -> row.put("sameField", detail.sameField).put("typeNull", detail.typeNull)
                .put("selValid", detail.selValid).put("connectionChanged", detail.connectionChanged)
            is TraceDetail.CommitVerified -> row.put("verified", detail.verified).put("check", detail.check)
            is TraceDetail.ChunkRecognized -> row.put("sampleStart", detail.sampleStart)
            null -> Unit
        }
        val line = row.toString() + "\n"
        writer.execute {
            if (!failed && !LabReceipts.append(file, line, maxBytes)) failed = true
        }
    }

    fun flush(): Boolean = try { writer.submit<Boolean> { !failed }.get() } catch (_: Exception) { false }
    @Synchronized fun close(): Boolean {
        closed = true
        return flush()
    }
}
