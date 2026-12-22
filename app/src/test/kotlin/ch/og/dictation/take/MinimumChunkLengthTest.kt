package ch.og.dictation.take

import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.PauseChunker
import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.recognition.Segmenter
import ch.og.dictation.recognition.Variant
import java.util.concurrent.Executor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class MinimumChunkLengthTest {
    private val whatWasDecoded = Recognizer { "${it.size}:${it.contentHashCode()}" }

    private fun takeText(minChunkS: Float, pauseAtSecond: Int? = null): String {
        val chunker = PauseChunker.of(Variant.Cutting(minChunkS = minChunkS))
        val segmenter = object : Segmenter {
            private var seconds = 0
            override fun accept(samples: FloatArray): List<Chunk> {
                val closed = listOfNotNull(chunker.append(samples, speechNow = true))
                seconds++
                return if (seconds == pauseAtSecond) closed + listOfNotNull(chunker.onSpeechEnd(seconds * SAMPLE_RATE.toLong())) else closed
            }
            override fun flush() = listOfNotNull(chunker.rest(speechNow = true))
            override fun reset() {}
        }
        val direct = Executor { it.run() }
        var text = ""
        val take = TakeTranscriber({ whatWasDecoded }, segmenter, direct, direct) {}
        for (second in 0 until 30) take.feed(FloatArray(SAMPLE_RATE) { (second * SAMPLE_RATE + it).toFloat() })
        take.finish { text = it.getOrThrow() }
        return text
    }

    @Test fun audioWithoutAPauseGivesTheSameTextAtThreeAndTwentySeconds() {
        assertEquals(takeText(20f), takeText(3f))
    }

    @Test fun aPauseIsWhereTheTwoLengthsDiffer() {
        assertNotEquals(takeText(20f, pauseAtSecond = 5), takeText(3f, pauseAtSecond = 5))
    }
}
