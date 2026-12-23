package ch.og.dictation.take

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.Segmenter
import ch.og.dictation.recognition.Variant
import ch.og.dictation.recognition.joinChunks
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

data class TimelineEvent(
    val phase: TracePhase, val ns: Long = System.nanoTime(), val chunkId: Int? = null,
    val samples: Int? = null, val active: Boolean? = null, val queued: Int? = null,
    val scheduledNs: Long? = null, val language: String? = null, val fallback: Boolean? = null,
    val sampleStart: Long? = null, val sampleEnd: Long? = null, val revision: Long? = null,
)

fun interface TimelineObserver { fun record(event: TimelineEvent) }

internal fun TimelineObserver?.emit(event: TimelineEvent) {
    if (this != null) runCatching { record(event) }
}

class TakeTranscriber(
    private val recognizer: () -> Recognizer,
    private val segmenter: Segmenter,
    private val decodeQueue: Executor,
    private val deliver: Executor,
    private val post: Variant.Post = Variant.Post(),
    private val timeline: TimelineObserver? = null,
    private val written: (String) -> String = { it },
    private val onTimedPreview: ((String, Long?) -> Unit)? = null,
    private val onPreview: (String) -> Unit,
) {
    private val texts = ArrayList<String>()
    private var begun = false
    private var failure: Throwable? = null
    @Volatile private var cancelled = false
    private val stateLock = Any()
    private var active = false
    private var queued = 0
    private var nextChunk = 0
    private var fedSamples = 0L
    private var fallbackChunkEnd = 0L
    private val deliveredChunk = AtomicInteger(-1)
    private var usablePreview = false
    @Volatile var decodedSamples = 0L
        private set

    fun drainPauses(): List<Long> = segmenter.drainPauses()

    fun timelineSnapshot(phase: TracePhase, scheduledNs: Long? = null) = synchronized(stateLock) {
        timeline?.emit(TimelineEvent(phase, active = active, queued = queued, scheduledNs = scheduledNs))
    }

    fun feed(samples: FloatArray) {
        if (cancelled) return
        fedSamples += samples.size
        for (c in segmenter.accept(samples)) submit(c)
    }

    fun finish(onDone: (Result<String>) -> Unit) {
        timelineSnapshot(TracePhase.FINISH_CALL)
        timeline?.emit(TimelineEvent(TracePhase.FLUSH_START))
        for (c in segmenter.flush()) submit(c)
        timeline?.emit(TimelineEvent(TracePhase.FLUSH_END))
        enqueue(Work.FINISH, null) {
            timelineSnapshot(TracePhase.FINISH_DRAIN)
            if (cancelled) return@enqueue
            val result = failure?.let { Result.failure(it) } ?: Result.success(written(joinChunks(texts, post.seamCapitalize)))
            deliver.execute { if (!cancelled) { timeline?.emit(TimelineEvent(TracePhase.FINAL_CALLBACK)); onDone(result) } }
        }
    }

    fun cancel() { cancelled = true }

    private enum class Work(val enqueued: TracePhase, val started: TracePhase, val ended: TracePhase) {
        CHUNK(TracePhase.CHUNK_ENQUEUE, TracePhase.CHUNK_WORKER_START, TracePhase.CHUNK_WORKER_END),
        FINISH(TracePhase.FINISH_ENQUEUE, TracePhase.FINISH_WORKER_START, TracePhase.FINISH_WORKER_END),
    }

    private fun enqueue(kind: Work, id: Int?, work: () -> Unit) {
        if (timeline == null) { decodeQueue.execute(work); return }
        synchronized(stateLock) {
            queued++
            timeline?.emit(TimelineEvent(kind.enqueued, chunkId = id, active = active, queued = queued))
        }
        val started = AtomicBoolean(false)
        try {
            decodeQueue.execute {
                started.set(true)
                synchronized(stateLock) { queued--; active = true }
                timeline?.emit(TimelineEvent(kind.started, chunkId = id))
                try { work() } finally {
                    synchronized(stateLock) { active = false }
                    timeline?.emit(TimelineEvent(kind.ended, chunkId = id))
                }
            }
        } catch (e: Throwable) {
            if (!started.get()) synchronized(stateLock) { queued-- }
            throw e
        }
    }

    private fun submit(chunk: Chunk) {
        val id = nextChunk++
        val start = chunk.startSample ?: fallbackChunkEnd
        val end = chunk.endSample ?: (start + chunk.samples.size)
        fallbackChunkEnd = maxOf(fallbackChunkEnd, end)
        timeline?.emit(TimelineEvent(TracePhase.CHUNK_READY, chunkId = id, samples = chunk.samples.size, sampleStart = start, sampleEnd = end))
        enqueue(Work.CHUNK, id) {
            if (cancelled || failure != null) return@enqueue
            if (post.skipSilentChunks && !chunk.speech) {
                decodedSamples = end
                return@enqueue
            }
            try {
                val rec = recognizer()
                if (!begun) { begun = true; timeline?.emit(TimelineEvent(TracePhase.FIRST_CLOSED_CHUNK_GATE, chunkId = id, samples = chunk.samples.size)); rec.beginTake(chunk.samples) }
                timeline?.emit(TimelineEvent(TracePhase.RECOGNITION_START, chunkId = id, samples = chunk.samples.size))
                val text = try { rec.transcribe(chunk.samples).trim() }
                    finally { timeline?.emit(TimelineEvent(TracePhase.RECOGNITION_END, chunkId = id, samples = chunk.samples.size)) }
                decodedSamples = end
                if (text.isEmpty()) return@enqueue
                texts.add(text)
                val joined = written(joinChunks(texts, post.seamCapitalize))
                deliver.execute { if (!cancelled && deliveredChunk.getAndUpdate { previous -> maxOf(previous, id) } < id) {
                    timeline?.emit(TimelineEvent(TracePhase.CHUNK_RECOGNIZED, chunkId = id, sampleStart = start))
                    if (!usablePreview) { usablePreview = true; timeline?.emit(TimelineEvent(TracePhase.FIRST_USABLE_PREVIEW, chunkId = id)) }
                    onPreview(joined)
                    onTimedPreview?.invoke(joined, end)
                } }
            } catch (e: Throwable) {
                failure = e
            }
        }
    }
}