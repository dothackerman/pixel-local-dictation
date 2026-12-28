package ch.og.dictation.audio

import java.util.concurrent.CountDownLatch
import org.junit.Assert.*
import org.junit.Test

class StopTailTest {
    private val rate = 16_000

    private val caller = Thread.currentThread()
    @Volatile private var now = 0L
    private val clock = { now }

    private inner class LaggingMicrophone(private val spoken: Int, private val beforeStop: Int) : Recorder.AudioInput {
        override val bufferSize = 320
        override val capacityBytes = 32_000
        val drained = CountDownLatch(1)
        @Volatile var tailAwaited = false
            private set
        @Volatile private var stopped = false
        private var position = 0

        fun awaitTailOrStop() {
            while (!stopped && !tailAwaited) {
                tailAwaited = caller.state == Thread.State.TIMED_WAITING
                Thread.sleep(1)
            }
        }
        override fun start() {}
        override fun read(buffer: ShortArray): Int {
            if (position >= beforeStop) { drained.countDown(); awaitTailOrStop() }
            if (stopped) return -1
            return readAvailable(buffer).also { if (it == 0) now += 10_000_000 }
        }
        override fun readAvailable(buffer: ShortArray): Int {
            val n = if (stopped) 0 else minOf(buffer.size, (if (tailAwaited) spoken else beforeStop) - position)
            buffer.fill(1000, 0, n)
            position += n
            return n
        }
        override fun stop() { stopped = true }
        override fun release() {}
    }

    private fun spoken(pcm: ByteArray): Int {
        var n = 0
        for (i in 0 until pcm.size / 2) {
            val s = (pcm[2 * i].toInt() and 0xff) or (pcm[2 * i + 1].toInt() shl 8)
            if (s == 1000) n++
        }
        return n
    }

    @Test fun stopRightAfterTheLastWordKeepsItThroughDeviceLatency() {
        val words = rate * 2
        val mic = LaggingMicrophone(words, beforeStop = words - rate * 120 / 1000)
        val recorder = Recorder(STOP_TAIL_MS, clock) { mic }
        recorder.start()
        mic.drained.await()
        val pcm = recorder.stop()
        assertEquals("every spoken sample must be in the take", words, spoken(pcm))
    }

    @Test fun stopAfterAStalledReaderDrainsTheBacklog() {
        val words = rate * 2
        val mic = LaggingMicrophone(words, beforeStop = words)
        val stalled = CountDownLatch(1)
        var stall = true
        val recorder = Recorder(STOP_TAIL_MS, clock) { mic }
        val fed = IntArray(1)
        recorder.start({ samples ->
            fed[0] += samples.count { it > 0f }
            if (stall && fed[0] >= rate * 9 / 5) {
                stall = false
                stalled.countDown()
                mic.awaitTailOrStop()
                now += 700_000_000
            }
        })
        stalled.await()
        val pcm = recorder.stop()
        assertEquals("unread device buffer must be drained", words, spoken(pcm))
        assertEquals("callbacks must see the same samples", words, fed[0])
    }

    @Test fun cancelDoesNotWaitForTheTail() {
        val mic = LaggingMicrophone(0, beforeStop = 0)
        val recorder = Recorder(2_000, clock) { mic }
        recorder.start()
        mic.drained.await()
        recorder.cancel()
        assertFalse("cancel waited for the tail", mic.tailAwaited)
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
