package ch.og.dictation.recognition

import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig

class VadSegmenter(private val v: Variant, private val vadModel: ModelFiles) : Segmenter {
    private var vad: Vad? = null
    private var chunker = newChunker()
    private var speech = SpeechPauses()

    private fun newChunker() = PauseChunker(
        minSamples = (v.cutting.minChunkS * SAMPLE_RATE).toInt(), padSamples = (v.cutting.padS * SAMPLE_RATE).toInt(),
        maxSamples = (v.cutting.maxChunkS * SAMPLE_RATE).toInt())

    private fun vad(): Vad = vad ?: run {
        val config = VadModelConfig()
        config.sileroVadModelConfig.model = vadModel.file("silero_vad.onnx")
        config.sileroVadModelConfig.minSilenceDuration = v.cutting.minSilenceS
        config.sileroVadModelConfig.minSpeechDuration = v.cutting.minSpeechS
        config.sileroVadModelConfig.maxSpeechDuration = v.cutting.vadMaxSpeechS
        config.sampleRate = SAMPLE_RATE
        Vad(vadModel.assets, config).also { vad = it }
    }

    override fun accept(samples: FloatArray): List<Chunk> {
        val out = ArrayList<Chunk>()
        val d = vad()
        d.acceptWaveform(samples)
        chunker.append(samples, d.isSpeechDetected())?.let(out::add)
        drain(d) { end -> chunker.onSpeechEnd(end)?.let(out::add) }
        return out
    }

    private fun drain(d: Vad, ended: (Long) -> Unit) {
        while (!d.empty()) {
            val s = d.front(); d.pop()
            val end = s.start.toLong() + s.samples.size
            speech.heard(s.start.toLong(), end)
            ended(end)
        }
    }

    override fun drainPauses(): List<Long> {
        vad?.let {
            it.flush()
            drain(it) {}
        }
        return speech.lengths
    }

    override fun flush(): List<Chunk> = listOfNotNull(chunker.rest(vad?.isSpeechDetected() ?: false))

    override fun reset() {
        vad?.release(); vad = null
        chunker = newChunker()
        speech = SpeechPauses()
    }
}
