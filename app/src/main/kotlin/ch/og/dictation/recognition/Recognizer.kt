package ch.og.dictation.recognition

const val SAMPLE_RATE = 16_000

fun interface Recognizer {
    fun transcribe(samples: FloatArray): String

    fun beginTake(firstChunk: FloatArray): String = ""
}

class Chunk(
    val samples: FloatArray,
    val speech: Boolean,
    val startSample: Long? = null,
    val endSample: Long? = startSample?.plus(samples.size),
)

interface Segmenter {
    fun accept(samples: FloatArray): List<Chunk>
    fun flush(): List<Chunk>
    fun drainPauses(): List<Long> = emptyList()
    fun reset()
}

class SwissSpelling(val inner: Recognizer) : Recognizer {
    override fun transcribe(samples: FloatArray): String =
        inner.transcribe(samples).replace("ß", "ss").replace("ẞ", "SS")
    override fun beginTake(firstChunk: FloatArray): String = inner.beginTake(firstChunk)
}

fun joinChunks(texts: List<String>, seamCapitalize: Boolean): String {
    val out = ArrayList<String>()
    for (raw in texts) {
        var t = raw.trim()
        if (t.isEmpty()) continue
        if (seamCapitalize && out.isNotEmpty() && out.last().last() in ".!?") t = t[0].uppercaseChar() + t.substring(1)
        out.add(t)
    }
    return out.joinToString(" ")
}

class SpeechPauses {
    private val gaps = ArrayList<Long>()
    private var speechEnd: Long? = null

    val lengths: List<Long> get() = gaps.toList()

    fun heard(start: Long, end: Long) {
        speechEnd?.let { if (start > it) gaps.add(start - it) }
        speechEnd = end
    }
}

class PauseChunker(private val minSamples: Int, private val padSamples: Int, private val maxSamples: Int = 0) {
    private var pending = FloatArray(1 shl 16)
    private var size = 0
    private var cutAt = 0L
    private var speechSeen = false

    fun append(samples: FloatArray, speechNow: Boolean = false): Chunk? {
        if (size + samples.size > pending.size) pending = pending.copyOf(maxOf(pending.size * 2, size + samples.size))
        samples.copyInto(pending, size)
        size += samples.size
        return if (maxSamples > 0 && size >= maxSamples) take(maxSamples, speechNow) else null
    }

    fun onSpeechEnd(speechEnd: Long): Chunk? {
        speechSeen = true
        val n = (minOf(speechEnd + padSamples, cutAt + size) - cutAt).toInt()
        if (n < minSamples) return null
        return take(n, false)
    }

    fun rest(speechNow: Boolean = false): Chunk? = if (size == 0) null else take(size, speechNow)

    private fun take(n: Int, speechNow: Boolean): Chunk {
        val start = cutAt
        val chunk = pending.copyOfRange(0, n)
        pending.copyInto(pending, 0, n, size)
        size -= n; cutAt += n
        val speech = speechSeen || speechNow
        speechSeen = false
        return Chunk(chunk, speech, start, start + n)
    }
}
