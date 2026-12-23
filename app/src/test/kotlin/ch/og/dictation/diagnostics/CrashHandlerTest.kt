package ch.og.dictation.diagnostics

import android.os.Process
import java.io.IOException
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowProcess

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class CrashHandlerTest {
    private var before: Thread.UncaughtExceptionHandler? = null
    private var handed: Throwable? = null
    private val cause = IOException("marker cause")
    private val failure = IllegalStateException("marker message", cause).apply { addSuppressed(RuntimeException("marker suppressed")) }

    @Before fun keepHandler() { before = Thread.getDefaultUncaughtExceptionHandler() }

    @After fun restoreHandler() { Thread.setDefaultUncaughtExceptionHandler(before) }

    private fun crash() = Thread { throw failure }.apply { start(); join() }

    @Test fun thePlatformHandlerThatEndsTheProcessGetsClassesAndFramesButNoMessage() {
        Thread.setDefaultUncaughtExceptionHandler { _, given -> handed = given }
        CrashHandler.install()
        crash()
        val printed = handed!!.stackTraceToString()
        assertTrue(printed, "java.lang.IllegalStateException" in printed)
        assertTrue(printed, "Caused by: java.lang.Throwable: java.io.IOException" in printed)
        assertFalse(printed, "marker" in printed)
        assertArrayEquals(failure.stackTrace, handed!!.stackTrace)
        assertArrayEquals(cause.stackTrace, handed!!.cause!!.stackTrace)
    }

    @Test fun theProcessEndsEvenWhenThePlatformHandlerFails() {
        Thread.setDefaultUncaughtExceptionHandler { _, _ -> error("report failed") }
        CrashHandler.install()
        crash()
        assertTrue(ShadowProcess.wasKilled(Process.myPid()))
    }
}
