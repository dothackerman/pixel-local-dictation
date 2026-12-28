package ch.og.dictation.take

import ch.og.dictation.audio.MicrophoneCapture
import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.Recorder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicReference
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class SettleCapturesTest {
    @get:Rule val owner = FreeMicrophoneOwner()

    private fun capture() = MicrophoneCapture(recorder = Recorder { FakeMicrophone() }).also { it.start { } }

    @Test fun aCaptureTheDeliveryStartsIsWaitedFor() {
        slowCaptureReports().use {
            val results = ManualExecutor()
            val capture = capture()
            var started = false
            var delivered = false
            owner.settleCaptures(emptyList()) {
                if (!started) capture.cancelWithResult { results.execute { delivered = true } }
                started = true
                results.drain()
            }
            assertTrue("the capture's result was not delivered", delivered)
        }
    }

    @Test fun aCaptureThatStartsAndEndsWithinTheDeliveryIsDelivered() {
        val results = ManualExecutor()
        val capture = capture()
        val reporter = AtomicReference<Thread>()
        val posted = CountDownLatch(1)
        var started = false
        var delivered = false
        owner.settleCaptures(emptyList()) {
            results.drain()
            if (!started) {
                started = true
                capture.cancelWithResult {
                    reporter.set(Thread.currentThread())
                    results.execute { delivered = true }
                    posted.countDown()
                }
                posted.awaitOrHang("the capture posted its result")
                reporter.get().joinOrHang("the capture thread ended")
            }
        }
        assertTrue("the capture's result was not delivered", delivered)
    }

    @Test fun aResultPostedBetweenTheDeliveryAndTheLookForRunningCapturesIsDelivered() {
        val testThread = Thread.currentThread()
        val results = ManualExecutor()
        val reporter = AtomicReference<Thread>()
        val freed = CountDownLatch(1)
        val report = CountDownLatch(1)
        val hold: (MicrophoneState) -> Unit = {
            if (!it.occupied && Thread.currentThread() !== testThread) {
                reporter.set(Thread.currentThread())
                freed.countDown()
                report.await()
            }
        }
        MicrophoneOwner.observe(hold)
        try {
            val capture = capture()
            var delivered = false
            capture.cancelWithResult { results.execute { delivered = true } }
            freed.awaitOrHang("the capture freed the microphone")
            owner.settleCaptures(emptyList()) {
                results.drain()
                report.countDown()
                reporter.get().joinOrHang("the capture thread ended")
            }
            assertTrue("the capture's result was not delivered", delivered)
        } finally {
            report.countDown()
            MicrophoneOwner.remove(hold)
        }
    }
}
