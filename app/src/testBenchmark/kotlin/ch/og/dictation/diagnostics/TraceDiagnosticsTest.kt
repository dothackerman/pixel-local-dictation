package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.Variant
import ch.og.dictation.take.CaptureReleaseUnconfirmed
import ch.og.dictation.take.EditorRetention
import ch.og.dictation.take.TakeCapture
import ch.og.dictation.take.TakeOutcome
import ch.og.dictation.take.TakeReceipt
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.TakeTraceFacts
import ch.og.dictation.take.TimelineEvent
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class TraceDiagnosticsTest {
    private val file: File = Files.createTempDirectory("take-diagnostics").resolve("trace.jsonl").toFile()
    private val trace = RotationTrace(file)
    private var recordings = false
    private val saved = mutableListOf<TakeResult>()
    private val recognizers = mutableListOf<String?>()
    private val lab = object : TraceDiagnostics.Lab {
        override val startup: StartupTrace? = null
        override fun beginStartupTake(): OpaqueId? = null
        override fun observeGeometry(take: OpaqueId?) {}
        override fun recordingEnabled() = recordings
        override fun saveRecording(pcm: ByteArray, result: TakeResult, recognizer: String?) { saved += result; recognizers += recognizer }
    }
    private val diagnostics = TraceDiagnostics(lab).also { it.attach(trace) }

    private fun rows(): List<JSONObject> { assertTrue(trace.flush()); return if (file.isFile) file.readLines().map(::JSONObject) else emptyList() }
    private fun events() = rows().map { it.getString("event") }

    @Test fun anEventCarriesExactlyTheFactsItWasGiven() {
        diagnostics.event(RotationEvent.INPUT_START_DONE,
            TakeTraceFacts(active = true, liveSession = false, view = 2, take = 3, rotation = 1, rotations = 4),
            flag = true, retention = EditorRetention.PASSWORD)
        diagnostics.event(RotationEvent.SERVICE_CREATE,
            TakeTraceFacts(active = false, liveSession = false, view = null, take = null, rotation = null, rotations = 0))
        val (first, second) = rows()
        assertEquals(true, first.getBoolean("active"))
        assertEquals("the live-session fact is the trace's authority column", false, first.getBoolean("authority"))
        assertEquals(true, first.getBoolean("flag"))
        assertEquals(2L, first.getLong("view"))
        assertEquals(3L, first.getLong("take"))
        assertEquals(1, first.getInt("rotation"))
        assertEquals(4L, first.getLong("rotations"))
        assertEquals("PASSWORD", first.getString("retention"))
        assertEquals(setOf("protocol", "process", "service", "sequence", "ns", "event", "active", "authority", "rotations"),
            second.keys().asSequence().toSet())
    }

    @Test fun aTakeEventCarriesOnlyItsTakeNumber() {
        diagnostics.takeEvent(RotationEvent.CAPTURE_PAUSED, 7)
        val row = rows().single()
        assertEquals("CAPTURE_PAUSED", row.getString("event"))
        assertEquals(setOf("protocol", "process", "service", "sequence", "ns", "event", "take"), row.keys().asSequence().toSet())
        assertEquals(7L, row.getLong("take"))
    }

    @Test fun everyOutcomeHasItsTerminalEvent() {
        TakeOutcome.entries.forEach { diagnostics.terminal(it, 1) }
        assertEquals(listOf("TERMINAL_COMPLETED", "TERMINAL_CANCELLED", "TERMINAL_INPUT_CHANGED", "TERMINAL_FAILED", "TERMINAL_COMMIT_REJECTED"), events())
    }

    @Test fun captureEventsAreWrittenBeforeTheTakeHearsOfThem() {
        val order = mutableListOf<String>()
        fun seen(what: String) { order += events().lastOrNull() + " then " + what }
        var stopResult: Result<ByteArray> = Result.success(byteArrayOf())
        var cancelResult: Result<Unit> = Result.success(Unit)
        var startFails = false
        val calls = mutableListOf<String>()
        val capture = diagnostics.takeStarting(5, null, true).traced(object : TakeCapture {
            override fun start(accept: (FloatArray) -> Unit) { if (startFails) error("no microphone") }
            override fun stop(done: (Result<ByteArray>) -> Unit) = done(stopResult)
            override fun cancel(done: () -> Unit) = done()
            override fun cancelWithResult(done: (Result<Unit>) -> Unit) = done(cancelResult)
            override fun pause() { calls += "pause" }
            override fun resume() { calls += "resume" }
        })
        capture.start {}
        assertEquals(emptyList<String>(), events())
        capture.stop { seen("stopped") }
        stopResult = Result.failure(CaptureReleaseUnconfirmed())
        capture.stop { seen("stop failed") }
        capture.cancel { seen("cancelled") }
        capture.cancelWithResult { seen("cancelled with result") }
        cancelResult = Result.failure(CaptureReleaseUnconfirmed())
        capture.cancelWithResult { seen("cancel failed") }
        startFails = true
        assertThrows(IllegalStateException::class.java) { capture.start {} }
        capture.pause(); capture.resume()
        assertEquals(listOf("pause", "resume"), calls)
        assertEquals(listOf("CAPTURE_RELEASED then stopped", "CAPTURE_FAILED then stop failed", "CAPTURE_RELEASED then cancelled",
            "CAPTURE_RELEASED then cancelled with result", "CAPTURE_FAILED then cancel failed"), order)
        assertEquals("CAPTURE_FAILED", events().last())
        assertTrue(rows().all { it.getLong("take") == 5L && !it.has("active") })
    }

    @Test fun onlyFourTimelinePhasesReachTheRotationTrace() {
        val take = diagnostics.takeStarting(2, null, true)
        take.captureStarted()
        take.event(RotationEvent.CAPTURE_INTERRUPTED)
        val observer = take.observer!!
        listOf(TracePhase.CAPTURE_START, TracePhase.FIRST_AUDIO, TracePhase.STOP_REQUESTED, TracePhase.CHUNK_READY, TracePhase.CAPTURE_STOPPED, TracePhase.FINAL_READY, TracePhase.COMMIT_ACCEPTED, TracePhase.TAKE_ENDED)
            .forEach { observer.record(TimelineEvent(it, ns = 1)) }
        assertEquals(listOf("CAPTURE_STARTED", "CAPTURE_INTERRUPTED", "STOP_REQUESTED", "CAPTURE_STOPPED", "FINAL_READY", "TAKE_ENDED"), events())
    }

    @Test fun aTakeKeepsTheTraceItStartedWith() {
        val take = diagnostics.takeStarting(1, null, true)
        val later = Files.createTempDirectory("take-diagnostics").resolve("later.jsonl").toFile()
        val second = RotationTrace(later)
        diagnostics.attach(second)
        take.event(RotationEvent.CAPTURE_RELEASED)
        diagnostics.takeEvent(RotationEvent.CAPTURE_RESUMED, 1)
        assertEquals(listOf("CAPTURE_RELEASED"), events())
        assertTrue(second.flush())
        assertEquals("CAPTURE_RESUMED", JSONObject(later.readLines().single()).getString("event"))
    }

    @Test fun withoutATraceNothingIsWrittenAndATakeHasNoObserver() {
        val silent = TraceDiagnostics(lab)
        assertFalse(silent.tracing)
        assertTrue(silent.attachable)
        silent.event(RotationEvent.INPUT_START, TakeTraceFacts(false, false, null, null, null, 0))
        silent.takeEvent(RotationEvent.CAPTURE_PAUSED, 1)
        silent.terminal(TakeOutcome.COMPLETED, 1)
        val take = silent.takeStarting(1, null, true)
        take.captureStarted()
        assertNull(take.observer)
        assertTrue(diagnostics.tracing)
        assertFalse("a live trace is not replaced", diagnostics.attachable)
        trace.close()
        assertTrue("a closed trace is", diagnostics.attachable)
        assertTrue(diagnostics.tracing)
    }

    @Test fun aRecordingIsSavedOnlyAsDecidedAtTheTakesStart() {
        val completed = TakeResult(TakeOutcome.COMPLETED, "words", emptyMap(), retentionEligible = true)
        val off = diagnostics.takeStarting(1, null, true)
        recordings = true
        val ineligible = diagnostics.takeStarting(2, null, false)
        val on = diagnostics.takeStarting(3, null, true)
        recordings = false
        assertFalse(off.savesRecording)
        assertFalse(ineligible.savesRecording)
        assertTrue("the switch is read at the take's start", on.savesRecording)
        off.finished(completed, ByteArray(4), TakeReceipt.None)
        ineligible.finished(completed, ByteArray(4), TakeReceipt.None)
        on.finished(completed.copy(interrupted = true), ByteArray(4), TakeReceipt.None)
        assertEquals("nothing is built or saved for a take that saves nothing, nor for an interrupted one", emptyList<TakeResult>(), saved)
        on.finished(completed, ByteArray(4), LiveReceipt(Variant.HISTORICAL_INT8) { null })
        assertEquals(listOf(completed), saved)
        assertEquals("the recording is saved under its own take's recognizer",
            listOf("parakeet-v3-matmul8 family=parakeet decoding=greedy_search beam=none dictionary=none sherpa-onnx-1.13.8 fingerprint=56811e53"),
            recognizers)
    }
}