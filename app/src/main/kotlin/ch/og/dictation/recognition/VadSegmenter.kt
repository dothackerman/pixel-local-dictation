package ch.og.dictation.recognition

import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig

interface SpeechDetector {
    val speaking: Boolean
    fun accept(samples: FloatArray)
    fun nextSpeechEnd(): Long?
    fun release()
}

class VadSegmenter(private val v: Variant, private val newDetector: () -> SpeechDetector) : Segmenter {
    constructor(v: Variant, vadModel: ModelFiles) : this(v, { SileroDetector(v, vadModel) })

    private var detector: SpeechDetector? = null
    private var chunker = newChunker()

    private fun newChunker() = PauseChunker(
        minSamples = (v.cutting.minChunkS * SAMPLE_RATE).toInt(), padSamples = (v.cutting.padS * SAMPLE_RATE).toInt(),
        maxSamples = (v.cutting.maxChunkS * SAMPLE_RATE).toInt())

    private fun detector(): SpeechDetector = detector ?: newDetector().also { detector = it }

    override fun accept(samples: FloatArray): List<Chunk> {
        val out = ArrayList<Chunk>()
        val d = detector()
        d.accept(samples)
        chunker.append(samples, d.speaking)?.let(out::add)
        while (true) chunker.onSpeechEnd(d.nextSpeechEnd() ?: break)?.let(out::add)
        return out
    }

    override fun flush(): List<Chunk> = listOfNotNull(chunker.rest(detector?.speaking ?: false))

    override fun reset() {
        detector?.release(); detector = null
        chunker = newChunker()
    }
}

private class SileroDetector(v: Variant, vadModel: ModelFiles) : SpeechDetector {
    private val vad = VadModelConfig().let { config ->
        config.sileroVadModelConfig.model = vadModel.file("silero_vad.onnx")
        config.sileroVadModelConfig.minSilenceDuration = v.cutting.minSilenceS
        config.sileroVadModelConfig.minSpeechDuration = v.cutting.minSpeechS
        config.sileroVadModelConfig.maxSpeechDuration = v.cutting.vadMaxSpeechS
        config.sampleRate = SAMPLE_RATE
        Vad(vadModel.assets, config)
    }

    override val speaking get() = vad.isSpeechDetected()

    override fun accept(samples: FloatArray) = vad.acceptWaveform(samples)

    override fun nextSpeechEnd(): Long? {
        if (vad.empty()) return null
        val segment = vad.front()
        vad.pop()
        return segment.start.toLong() + segment.samples.size
    }

    override fun release() = vad.release()
}
