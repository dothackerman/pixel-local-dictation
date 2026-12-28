package ch.og.dictation.recognition

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.take.TimelineEvent
import ch.og.dictation.take.TimelineObserver
import ch.og.dictation.take.emit
object Pipeline {
    fun runtime(
        v: Variant, model: ModelFiles, vad: ModelFiles,
        queue: java.util.concurrent.Executor, hotwordsPath: String = "", timeline: TimelineObserver? = null,
        written: (String) -> String = { it },
    ) = DictationRuntime(v, queue, { recognizer(v, model, hotwordsPath, timeline) },
        { VadSegmenter(v, vad) }, written, ::release)

    fun recognizer(v: Variant, model: ModelFiles, hotwordsPath: String = "", timeline: TimelineObserver? = null): Recognizer {
        fun buildAsr(build: () -> SherpaRecognizer): SherpaRecognizer {
            timeline?.emit(TimelineEvent(TracePhase.ASR_LOAD_START))
            val recognizer = try { build() }
                finally { timeline?.emit(TimelineEvent(TracePhase.ASR_LOAD_END)) }
            timeline?.emit(TimelineEvent(TracePhase.ASR_READY))
            return recognizer
        }
        val inner: Recognizer = buildAsr { SherpaRecognizer.parakeet(v, model, hotwordsPath) }
        return if (v.post.swissSs) SwissSpelling(inner) else inner
    }

    fun release(r: Recognizer) {
        when (r) {
            is SwissSpelling -> release(r.inner)
            is SherpaRecognizer -> r.release()
            is DictionaryModelLeases.Lease -> r.release()
        }
    }
}