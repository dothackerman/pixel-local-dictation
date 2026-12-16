package ch.og.dictation.audio

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Test

// Stop pressed right after the last word: speech still in the microphone pipeline or unread in the
// device buffer must reach the take.
class StopTailTest {
    private val rate = 16_000

    // Real-time source: sample i becomes readable latencyMs after it was spoken; blocking reads wait for a full buffer.
    private class ClockedMicrophone(private val latencyMs: Long, private val spokenUntil: Int) : Recorder.AudioInput {
        override val bufferSize = 320
        override val capacityBytes = 32_000
        private val lock = Object()
        @Volatile private var t0 = 0L
        @Volatile private var stopped = false
        private var position = 0
        private fun readable() = maxOf(0L, (System.nanoTime() - t0) / 1_000_000 - latencyMs).toInt() * 16
        private fun fill(buffer: ShortArray, n: Int): Int {
            for (i in 0 until n) buffer[i] = if (position + i < spokenUntil) 1000 else 0
            position += n
            return n
        }
        fun spokenAtMs(sample: Int) = sample / 16L
        override fun start() { t0 = System.nanoTime() }
        override fun read(buffer: ShortArray): Int {
            while (true) {
                synchronized(lock) {
                    if (stopped) return -1
                    if (readable() - position >= buffer.size) return fill(buffer, buffer.size)
                }
                Thread.sleep(1)
            }
        }
        override fun readAvailable(buffer: ShortArray): Int = synchronized(lock) {
            if (stopped) 0 else fill(buffer, minOf(buffer.size, readable() - position))
        }
        override fun stop() { synchronized(lock) { stopped = true } }
        override fun release() {}
        fun startedAt() = t0
    }

    private fun spoken(pcm: ByteArray): Int {
        var n = 0
        for (i in 0 until pcm.size / 2) {
            val s = (pcm[2 * i].toInt() and 0xff) or (pcm[2 * i + 1].toInt() shl 8)
            if (s == 1000) n++
        }
        return n
    }

    private fun sleepUntil(ns: Long) { while (System.nanoTime() < ns) Thread.sleep(1) }

    @Test fun stopRightAfterTheLastWordKeepsItThroughDeviceLatency() {
        val words = rate * 2
        val mic = ClockedMicrophone(latencyMs = 120, spokenUntil = words)
        val recorder = Recorder(STOP_TAIL_MS) { mic }
        recorder.start()
        sleepUntil(mic.startedAt() + (mic.spokenAtMs(words) + 50) * 1_000_000)
        val pcm = recorder.stop()
        assertEquals("every spoken sample must be in the take", words, spoken(pcm))
    }

    @Test fun stopAfterAStalledReaderDrainsTheBacklog() {
        val words = rate * 2
        val mic = ClockedMicrophone(latencyMs = 20, spokenUntil = words)
        val stalled = CountDownLatch(1)
        var stall = true
        val recorder = Recorder(STOP_TAIL_MS) { mic }
        val fed = IntArray(1)
        recorder.start({ samples ->
            fed[0] += samples.count { it > 0f }
            if (stall && fed[0] >= rate * 9 / 5) { stall = false; stalled.countDown(); Thread.sleep(700) }
        })
        assertTrue(stalled.await(3, TimeUnit.SECONDS))
        sleepUntil(mic.startedAt() + (mic.spokenAtMs(words) + 30) * 1_000_000)
        val pcm = recorder.stop()
        assertEquals("unread device buffer must be drained", words, spoken(pcm))
        assertEquals("callbacks must see the same samples", words, fed[0])
    }

    @Test fun cancelDoesNotWaitForTheTail() {
        val mic = ClockedMicrophone(latencyMs = 0, spokenUntil = 0)
        val recorder = Recorder(2_000) { mic }
        recorder.start()
        val started = System.nanoTime()
        recorder.cancel()
        assertTrue(System.nanoTime() - started < 1_000_000_000)
        assertFalse(recorder.isRunning)
    }

    @Test fun stopWithoutTimelyReadsFallsBackToAnImmediateStop() {
        val mic = object : Recorder.AudioInput {
            private val gate = CountDownLatch(1)
            override val bufferSize = 8
            override fun start() {}
            override fun read(buffer: ShortArray): Int { gate.await(); return -1 }
            override fun stop() { gate.countDown() }
            override fun release() {}
        }
        var ended = 0
        val recorder = Recorder(50) { mic }
        recorder.start(onEnded = { ended++ })
        recorder.stop()
        assertFalse(recorder.isRunning)
        assertEquals(0, ended)
    }
}
