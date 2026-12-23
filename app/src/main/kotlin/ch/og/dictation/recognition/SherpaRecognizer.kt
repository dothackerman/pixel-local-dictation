package ch.og.dictation.recognition

import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.diagnostics.LogFact
import ch.og.dictation.diagnostics.LogKey
import android.os.Process
import android.os.SystemClock
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig

class SherpaRecognizer(private val recognizer: OfflineRecognizer) : Recognizer {
    companion object {
        fun parakeet(v: Variant, m: ModelFiles, hotwordsPath: String = "", perStreamDictionary: Boolean = false): SherpaRecognizer {
            val config = OfflineRecognizerConfig()
            config.modelConfig.transducer.encoder = m.onnx("encoder")
            config.modelConfig.transducer.decoder = m.onnx("decoder")
            config.modelConfig.transducer.joiner = m.onnx("joiner")
            config.modelConfig.tokens = m.tokens()
            config.modelConfig.modelType = "nemo_transducer"
            config.modelConfig.numThreads = v.threads
            config.modelConfig.provider = RuntimeConfig.provider(v, m)
            config.decodingMethod = v.decoding.method
            config.maxActivePaths = v.decoding.maxActivePaths
            config.blankPenalty = v.decoding.blankPenalty
            if (hotwordsPath.isNotEmpty() || perStreamDictionary) {
                config.hotwordsFile = hotwordsPath
                config.hotwordsScore = v.hotwords.score
                config.modelConfig.modelingUnit = "bpe"
                config.modelConfig.bpeVocab = m.suffixed(".vocab")
            }
            return load(config, m)
        }

        private fun load(config: OfflineRecognizerConfig, m: ModelFiles): SherpaRecognizer {
            val started = SystemClock.elapsedRealtime()
            val rec = OfflineRecognizer(m.assets, config)
            Diagnostics.log(LogEvent.MODEL_LOADED,
                LogFact(LogKey.DURATION_MS, SystemClock.elapsedRealtime() - started), LogFact(LogKey.PID, Process.myPid()))
            return SherpaRecognizer(rec)
        }
    }

    override fun transcribe(samples: FloatArray): String = transcribe(samples, emptyMap())

    fun transcribe(samples: FloatArray, options: Map<String, String>, dictionary: String? = null): String {
        val started = SystemClock.elapsedRealtime()
        val stream = if (dictionary == null) recognizer.createStream() else recognizer.createStream(dictionary)
        try {
            for ((k, value) in options) stream.setOption(k, value)
            stream.acceptWaveform(samples, SAMPLE_RATE)
            recognizer.decode(stream)
            val result = recognizer.getResult(stream)
            val text = result.text
            Diagnostics.log(LogEvent.CHUNK_DECODED, LogFact(LogKey.AUDIO_MS, samples.size * 1000L / SAMPLE_RATE),
                LogFact(LogKey.DURATION_MS, SystemClock.elapsedRealtime() - started), LogFact(LogKey.PID, Process.myPid()))
            return text
        } finally {
            stream.release()
        }
    }

    fun release() = recognizer.release()
}
