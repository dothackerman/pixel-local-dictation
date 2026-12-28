package ch.og.dictation.take

import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.recognition.SpeechDetector
import ch.og.dictation.recognition.VadSegmenter
import ch.og.dictation.recognition.Variant
import java.util.concurrent.Executor
import org.junit.Assert.assertEquals
import org.junit.Test

class MinimumChunkLengthTest {
    private class ScriptedPauses(vararg atSecond: Int) : SpeechDetector {
        private val ends = atSecond.map { it * SAMPLE_RATE.toLong() }.toMutableList()
        private var fed = 0L
        override val speaking = true
        override fun accept(samples: FloatArray) { fed += samples.size }
        override fun nextSpeechEnd() =
            if (ends.isNotEmpty() && fed >= ends.first() + SAMPLE_RATE) ends.removeAt(0) else null
        override fun release() {}
    }

    private class Decoded(val chunkSamples: List<Int>, val text: String)

    private fun take(minChunkS: Float, pauses: ScriptedPauses): Decoded {
        val lengths = ArrayList<Int>()
        val recognizer = Recognizer { lengths.add(it.size); "${it.size}:${it.contentHashCode()}" }
        val segmenter = VadSegmenter(Variant(cutting = Variant.Cutting(minChunkS = minChunkS))) { pauses }
        val direct = Executor { it.run() }
        var text = ""
        val take = TakeTranscriber({ recognizer }, segmenter, direct, direct) {}
        for (second in 0 until 30) take.feed(FloatArray(SAMPLE_RATE) { (second * SAMPLE_RATE + it).toFloat() })
        take.finish { text = it.getOrThrow() }
        return Decoded(lengths, text)
    }

    @Test fun aPauseCutsOnceTheMinimumLengthIsReached() {
        assertEquals(listOf(86_400, 112_000, 281_600), take(3f, ScriptedPauses(5, 12)).chunkSamples)
        assertEquals(listOf(480_000), take(20f, ScriptedPauses(5, 12)).chunkSamples)
    }

    @Test fun audioWithoutAPauseGivesTheSameTextAtThreeAndTwentySeconds() {
        val short = take(3f, ScriptedPauses())
        val long = take(20f, ScriptedPauses())
        assertEquals(listOf(480_000), short.chunkSamples)
        assertEquals(long.text, short.text)
    }
}
