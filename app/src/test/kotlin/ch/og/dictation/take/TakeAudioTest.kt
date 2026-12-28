package ch.og.dictation.take

import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.Segmenter
import java.util.concurrent.Executor
import org.junit.Assert.assertEquals
import org.junit.Test

class TakeAudioTest {
    private val direct = Executor { it.run() }
    private val decode = ManualExecutor()
    private val capture = FakeCapture(acknowledgesCancel = true)
    private var result: TakeResult? = null
    private var reset = false

    private val segments = object : Segmenter {
        override fun accept(samples: FloatArray) = listOf(Chunk(samples, true))
        override fun flush() = emptyList<Chunk>()
        override fun drainPauses() = if (reset) emptyList() else listOf(12_800L, 20_000L)
        override fun reset() { reset = true }
    }

    private val session = syntheticRuntime(decode, { segments }) { "words" }.open(capture, object : TakeOutput {
        override fun commit(text: String) = true
        override fun returnToKeyboard() = true
        override fun finished(result: TakeResult, pcm: ByteArray) { this@TakeAudioTest.result = result }
    }, direct).also { it.start() }

    private fun say(samples: Int) = capture.feed(FloatArray(samples))

    private fun release() {
        capture.drained(Result.success(byteArrayOf()))
        decode.drain()
    }

    @Test fun aStoppedTakeCountsItsAudioItsPausesAndAsUndecodedAtStopAlsoTheAudioThatArrivesAfterStop() {
        say(16_000)
        decode.drain()
        say(8_000)
        session.stop()
        say(1_600)
        release()

        assertEquals(TakeAudio(samples = 25_600, pauses = listOf(12_800L, 20_000L), undecodedAtStop = 9_600), result!!.audio)
    }

    @Test fun aCancelledTakeHasNoStopAndSoNothingLeftToDecodeAtStop() {
        say(16_000)
        session.cancel()

        assertEquals(TakeAudio(samples = 16_000, pauses = listOf(12_800L, 20_000L), undecodedAtStop = null), result!!.audio)
    }
}
