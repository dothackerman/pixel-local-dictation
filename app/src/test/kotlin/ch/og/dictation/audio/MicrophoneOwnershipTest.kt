package ch.og.dictation.audio

import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.take.FreeMicrophoneOwner
import ch.og.dictation.take.MicrophoneState
import ch.og.dictation.take.TakeOutput
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.syntheticRuntime
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class MicrophoneOwnershipTest {
    @get:Rule val owner = FreeMicrophoneOwner()

    @Test fun replacementRetriesOldSessionReleaseBeforeStartingAnotherMicrophone() {
        val first = FakeMicrophone(failedReleases = 1)
        val second = FakeMicrophone()
        val original = MicrophoneCapture(recorder = Recorder { first })
        val replacement = MicrophoneCapture(recorder = Recorder { second })
        val starts = { first.starts.get() + second.starts.get() }
        val direct = Executor { it.run() }
        val runtime = syntheticRuntime(direct) { "" }
        val finished = CountDownLatch(1)
        val failed = CountDownLatch(1)
        val listener: (MicrophoneState) -> Unit = { if (it.releaseFailed) failed.countDown() }
        MicrophoneOwner.observe(listener)
        val output = object : TakeOutput {
            override fun preview(text: String) {}
            override fun commit(text: String) = false
            override fun returnToKeyboard() = false
            override fun finished(result: TakeResult, pcm: ByteArray) { finished.countDown() }
        }
        val take = runtime.open(original, output, direct)
        take.start()
        original.setReleaseRetry { take.retryCaptureRelease() }
        take.interrupt()
        assertTrue(failed.await(2, TimeUnit.SECONDS))
        assertTrue(take.active)
        assertTrue(runCatching { replacement.start {} }.isFailure)
        assertEquals(1, starts())
        val deniedCleanup = CountDownLatch(1)
        replacement.cancelWithResult { deniedCleanup.countDown() }
        assertTrue(deniedCleanup.await(2, TimeUnit.SECONDS))
        assertTrue(MicrophoneOwner.state().occupied)
        assertThrows(IllegalStateException::class.java) { runtime.close() }
        MicrophoneOwner.retryRelease()
        assertTrue(finished.await(2, TimeUnit.SECONDS))
        assertFalse(take.active)
        assertFalse(MicrophoneOwner.state().occupied)
        assertEquals(1, starts()) // release never starts a new microphone
        replacement.start { }
        assertEquals(2, starts())
        val cleanup = CountDownLatch(1)
        replacement.cancelWithResult { cleanup.countDown() }
        assertTrue(cleanup.await(2, TimeUnit.SECONDS))
        MicrophoneOwner.remove(listener)
        runtime.close()
    }
}
