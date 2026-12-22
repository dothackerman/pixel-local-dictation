package ch.og.dictation.diagnostics

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files

class RotationTraceTest {
    @Test fun recordsOnlyTypedMetadataInOrderAndFlushes() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file)
        trace.event(RotationEvent.SERVICE_CREATE, active = false, authority = false)
        trace.event(RotationEvent.INPUT_START, active = true, authority = true, flag = true, view = 2, take = 3)
        assertTrue(trace.flush())
        val rows = file.readLines().map(::JSONObject)
        assertEquals(2, rows.size)
        assertEquals(listOf("SERVICE_CREATE", "INPUT_START"), rows.map { it.getString("event") })
        assertEquals(listOf(1, 2), rows.map { it.getInt("sequence") })
        assertEquals(setOf("protocol", "process", "service", "sequence", "ns", "event", "active", "authority"), rows[0].keys().asSequence().toSet())
        assertEquals(true, rows[1].getBoolean("flag"))
        assertEquals(2L, rows[1].getLong("view"))
        assertEquals(3L, rows[1].getLong("take"))
        trace.close()
    }

    @Test fun rowsCarryDisplayRotationAndRotationChangeCount() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file)
        trace.event(RotationEvent.CONFIGURATION, rotation = 1, rotations = 2)
        trace.close()
        val row = JSONObject(file.readLines().single())
        assertEquals(1, row.getInt("rotation"))
        assertEquals(2L, row.getLong("rotations"))
    }

    @Test fun closeFlushesAndIgnoresLaterEvents() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file)
        trace.event(RotationEvent.SERVICE_CREATE)
        trace.close()
        trace.event(RotationEvent.INPUT_START)
        assertEquals(1, file.readLines().size)
    }

    @Test fun fullFileRotatesAndKeepsRecording() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file, maxBytes = 300)
        repeat(6) { trace.event(RotationEvent.CONFIGURATION, rotation = it) }
        assertTrue(trace.flush())
        assertTrue(file.length() <= 300)
        val rows = LabReceipts.lines(file).map(::JSONObject)
        assertTrue(LabReceipts.previous(file).isFile)
        assertEquals(rows.map { it.getInt("sequence") }.sorted(), rows.map { it.getInt("sequence") })
        assertEquals(6, rows.last().getInt("sequence"))
        trace.close()
    }

    @Test fun rowLargerThanTheCapReportsFailureWithoutAppendingPartialRow() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file, maxBytes = 1)
        trace.event(RotationEvent.SERVICE_CREATE)
        assertFalse(trace.flush())
        assertFalse(file.exists())
        trace.close()
    }
}

class RotationProbeCompletionTest {
    private val RUN = "00000000-0000-4000-8000-000000000123"
    @Test fun completionRequiresViewTeardownAndTerminalAcknowledgement() {
        val file = Files.createTempDirectory("rotation-completion").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-capture-rotation")
        val trace = RotationTrace(file)
        trace.event(RotationEvent.INPUT_VIEW_START)
        trace.event(RotationEvent.CAPTURE_START, take = 1)
        assertFalse(RotationTrace.finishProbe(0))
        trace.event(RotationEvent.INPUT_VIEW_FINISH_DONE)
        trace.event(RotationEvent.TAKE_ENDED, take = 1)
        assertFalse(RotationTrace.finishProbe(0))
        trace.event(RotationEvent.CAPTURE_STARTED, take = 1)
        assertFalse(RotationTrace.finishProbe(0))
        trace.event(RotationEvent.TERMINAL_CANCELLED, take = 1)
        assertFalse(RotationTrace.finishProbe(0))
        trace.event(RotationEvent.CAPTURE_RELEASED, take = 1)
        assertTrue(RotationTrace.finishProbe(0))
        assertFalse(RotationTrace.probeActive())
    }

    @Test fun attachingToAnAlreadyActiveTakeCannotProduceAValidProbe() {
        val file = Files.createTempDirectory("rotation-active").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-capture-rotation")
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.SERVICE_ATTACH, active = true)
            trace.event(RotationEvent.INPUT_VIEW_START)
            trace.event(RotationEvent.CAPTURE_START, take = 1)
            trace.event(RotationEvent.CAPTURE_RELEASED, take = 1)
            trace.event(RotationEvent.TERMINAL_FAILED, take = 1)
            trace.event(RotationEvent.INPUT_VIEW_FINISH_DONE)
            assertFalse(RotationTrace.finishProbe(0))
        } finally { RotationTrace.abortProbe() }
    }

    @Test fun noCaptureCannotProduceAValidProbe() {
        val file = Files.createTempDirectory("rotation-empty").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-capture-rotation")
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.INPUT_VIEW_START)
            trace.event(RotationEvent.INPUT_VIEW_FINISH_DONE)
            assertFalse(RotationTrace.finishProbe(0))
        } finally { RotationTrace.abortProbe() }
    }

    @Test fun requestedButNeverAcquiredCaptureCannotPass() {
        val file = Files.createTempDirectory("rotation-no-acquire").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-capture-rotation", RUN)
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.INPUT_VIEW_START)
            trace.event(RotationEvent.CAPTURE_START, take = 1)
            trace.event(RotationEvent.CAPTURE_FAILED, take = 1)
            trace.event(RotationEvent.CAPTURE_NOT_ACQUIRED, take = 1)
            trace.event(RotationEvent.TERMINAL_FAILED, take = 1)
            trace.event(RotationEvent.CAPTURE_RELEASED, take = 1)
            trace.event(RotationEvent.INPUT_VIEW_FINISH_DONE)
            assertFalse(RotationTrace.finishProbe(0))
        } finally { RotationTrace.abortProbe() }
    }

    @Test fun continuityProbeRecordsRecognizedChunkPosition() {
        val file = Files.createTempDirectory("rotation-recognition").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("demo52-hidden", recordRecognition = true)
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.CHUNK_RECOGNIZED, take = 1, detail = TraceDetail.ChunkRecognized(32_000L))
            assertTrue(trace.flush())
            val row = JSONObject(file.readLines().single())
            assertEquals(RotationEvent.CHUNK_RECOGNIZED.name, row.getString("event"))
            assertEquals(32_000L, row.getLong("sampleStart"))
        } finally { RotationTrace.abortProbe() }
    }

    @Test fun rowsIdentifyNamedRunWithoutContentFields() {
        val file = Files.createTempDirectory("rotation-metadata").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-finishing-rotation", RUN)
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.INPUT_START)
            assertTrue(trace.flush())
            val row = JSONObject(file.readLines().single())
            assertEquals("app-finishing-rotation", row.getString("case"))
            assertEquals(RUN, row.getString("run"))
            assertEquals(setOf("protocol", "process", "service", "sequence", "ns", "event", "case", "run"),
                row.keys().asSequence().toSet())
        } finally { RotationTrace.abortProbe() }
    }
    @Test fun everyRequestedTakeMustActuallyStart() {
        val file = Files.createTempDirectory("rotation-two-takes").resolve("trace.jsonl").toFile()
        RotationTrace.beginProbe("app-focus")
        try {
            val trace = RotationTrace(file)
            trace.event(RotationEvent.INPUT_VIEW_START)
            trace.event(RotationEvent.CAPTURE_START, take = 1)
            trace.event(RotationEvent.CAPTURE_STARTED, take = 1)
            trace.event(RotationEvent.TERMINAL_CANCELLED, take = 1)
            trace.event(RotationEvent.CAPTURE_RELEASED, take = 1)
            trace.event(RotationEvent.CAPTURE_START, take = 2)
            trace.event(RotationEvent.TERMINAL_CANCELLED, take = 2)
            trace.event(RotationEvent.CAPTURE_RELEASED, take = 2)
            trace.event(RotationEvent.INPUT_VIEW_FINISH_DONE)
            assertFalse(RotationTrace.finishProbe(0))
        } finally { RotationTrace.abortProbe() }
    }

    @Test fun rejectsUnknownCase() {
        assertThrows(IllegalArgumentException::class.java) { RotationTrace.beginProbe("unknown") }
    }

    @Test fun aRunIsAnOpaqueIdNotFreeText() {
        assertThrows(IllegalArgumentException::class.java) { RotationTrace.beginProbe("app-focus", "some-dictated-words") }
    }

    @Test fun guidedControlCasesAreAllowedWithBoundedLongerDeadlines() {
        for (name in listOf("signal-cancel-recording", "signal-cancel-finishing")) {
            RotationTrace.beginProbe(name, RUN, minutes = 12)
            assertTrue(RotationTrace.probeActive())
            RotationTrace.abortProbe()
        }
        assertThrows(IllegalArgumentException::class.java) { RotationTrace.beginProbe("signal-cancel-recording", minutes = 0) }
        assertThrows(IllegalArgumentException::class.java) { RotationTrace.beginProbe("signal-cancel-recording", minutes = 16) }
    }

    @Test fun holdOutcomesAreFixedEventNames() {
        val file = Files.createTempDirectory("rotation-trace").resolve("trace.jsonl").toFile()
        val trace = RotationTrace(file)
        for (e in listOf(RotationEvent.HOLD_ENTERED, RotationEvent.HOLD_SILENCED, RotationEvent.HOLD_GAP_EXPIRED, RotationEvent.HOLD_SETTLED)) trace.event(e)
        trace.close()
        assertEquals(listOf("HOLD_ENTERED", "HOLD_SILENCED", "HOLD_GAP_EXPIRED", "HOLD_SETTLED"), file.readLines().map { JSONObject(it).getString("event") })
    }
}
