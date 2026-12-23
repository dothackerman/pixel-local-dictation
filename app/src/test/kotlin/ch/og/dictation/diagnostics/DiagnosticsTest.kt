package ch.og.dictation.diagnostics

import android.util.Log
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowLog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class DiagnosticsTest {
    @Before fun emptyLog() { ShadowLog.reset() }

    private fun written() = ShadowLog.getLogsForTag("Dictation")

    @Test fun anEventIsItsNameAndItsFacts() {
        Diagnostics.log(LogEvent.INPUT_START, LogFact(LogKey.RESTARTING, true), LogFact(LogKey.TAKE_ACTIVE, false))
        Diagnostics.log(LogEvent.MODEL_LOADED, LogFact(LogKey.DURATION_MS, 12L), LogFact(LogKey.PID, 7))
        Diagnostics.log(LogEvent.NO_PREVIOUS_IME)
        Diagnostics.log(LogEvent.TAKE_FAILED)
        assertEquals(listOf("INPUT_START restarting=true takeActive=false", "MODEL_LOADED durationMs=12 pid=7",
            "NO_PREVIOUS_IME", "TAKE_FAILED"), written().map { it.msg })
        assertEquals(listOf(Log.INFO, Log.INFO, Log.WARN, Log.ERROR), written().map { it.type })
    }

    @Test fun anExceptionIsItsClassAndStackFramesNeverItsMessage() {
        val cause = IOException("marker cause")
        val failure = IllegalStateException("marker message", cause).apply { addSuppressed(RuntimeException("marker suppressed")) }
        Diagnostics.log(LogEvent.MODEL_LOAD_FAILED, failure = failure)
        val lines = written().map { it.msg }
        assertEquals(listOf("MODEL_LOAD_FAILED", "java.lang.IllegalStateException"), lines.take(2))
        assertTrue(lines.contains("Caused by: java.io.IOException"))
        assertEquals(failure.stackTrace.size + cause.stackTrace.size, lines.count { it.startsWith("\tat ") })
        assertTrue(lines.any { it.startsWith("\tat ch.og.dictation.diagnostics.DiagnosticsTest.") })
        assertFalse(lines.any { "marker" in it })
        written().forEach { assertNull("the platform would print the message", it.throwable) }
    }

    @Test fun aReceiptIsLoggedByItsFixedName() {
        Diagnostics.log(LogEvent.RECEIPT_ROW_FAILED, LogFact(LogKey.RECEIPT, LabReceipt.LIVE_RESULTS))
        assertTrue(ShadowLog.getLogs().any { it.msg.contains("RECEIPT_ROW_FAILED receipt=live-results") })
    }

    @Test fun aCauseThatLoopsBackIsWrittenOnce() {
        val first = IllegalStateException("marker")
        first.initCause(RuntimeException("marker", first))
        Diagnostics.log(LogEvent.MODEL_LOAD_FAILED, failure = first)
        assertEquals(1, written().count { it.msg == "Caused by: java.lang.RuntimeException" })
        assertEquals(1, written().count { it.msg == "java.lang.IllegalStateException" })
    }
}