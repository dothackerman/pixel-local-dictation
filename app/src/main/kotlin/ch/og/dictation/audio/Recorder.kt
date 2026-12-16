package ch.og.dictation.audio

import ch.og.dictation.recognition.SAMPLE_RATE
import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.io.ByteArrayOutputStream

// Stop keeps reading this long, then drains what the device still holds: words said just before
// Stop are still in the microphone pipeline or unread in the buffer.
internal const val STOP_TAIL_MS = 300L
private const val STOP_GRACE_MS = 500L

class Recorder internal constructor(private val stopTailMs: Long = 0, private val createInput: () -> AudioInput) {
    constructor() : this(STOP_TAIL_MS, { androidInput() })

    internal interface AudioInput {
        val bufferSize: Int
        val capacityBytes: Int get() = bufferSize
        fun start()
        fun read(buffer: ShortArray): Int
        fun readAvailable(buffer: ShortArray): Int = 0
        fun stop()
        fun release()
    }

    companion object {
        @SuppressLint("MissingPermission")
        private fun androidInput(): AudioInput {
            val minBuf = AudioRecord.getMinBufferSize(SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            val capacity = maxOf(minBuf * 4, SAMPLE_RATE * 2)
            val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, capacity)
            return object : AudioInput {
                override val bufferSize = minBuf
                override val capacityBytes = capacity
                override fun start() {
                    check(rec.state == AudioRecord.STATE_INITIALIZED) { "AudioRecord failed to initialise" }
                    rec.startRecording()
                }
                override fun read(buffer: ShortArray) = rec.read(buffer, 0, buffer.size)
                override fun readAvailable(buffer: ShortArray) = rec.read(buffer, 0, buffer.size, AudioRecord.READ_NON_BLOCKING)
                override fun stop() { if (rec.recordingState == AudioRecord.RECORDSTATE_RECORDING) rec.stop() }
                override fun release() = rec.release()
            }
        }
    }

    @Volatile private var capturing = false
    @Volatile private var paused = false
    @Volatile private var stopping = false
    @Volatile private var finishAtNs = Long.MAX_VALUE
    private var thread: Thread? = null
    private var record: AudioInput? = null
    private var onSamples: (FloatArray) -> Unit = {}
    private var onEnded: (() -> Unit)? = null
    private val buffer = ByteArrayOutputStream()
    val isRunning: Boolean get() = record != null

    fun start(onSamples: (FloatArray) -> Unit = {}, onStarted: (() -> Unit)? = null, onEnded: (() -> Unit)? = null) {
        check(record == null) { "capture still owned" }
        val rec = createInput()
        record = rec
        buffer.reset()
        this.onSamples = onSamples
        this.onEnded = onEnded
        paused = false
        stopping = false
        finishAtNs = Long.MAX_VALUE
        try { rec.start() } catch (failure: Throwable) {
            try { rec.release(); record = null } catch (_: Throwable) { }
            throw failure
        }
        onStarted?.let { runCatching(it) }
        capturing = true
        thread = read(rec)
    }

    private fun read(rec: AudioInput) = Thread {
        val chunk = ShortArray(rec.bufferSize / 2)
        val bytes = ByteArray(rec.bufferSize)
        fun deliver(n: Int) {
            for (i in 0 until n) {
                bytes[2 * i] = chunk[i].toByte(); bytes[2 * i + 1] = (chunk[i].toInt() shr 8).toByte()
            }
            synchronized(buffer) { buffer.write(bytes, 0, 2 * n) }
            onSamples(FloatArray(n) { chunk[it] / 32768f })
        }
        try {
            while (capturing) {
                if (System.nanoTime() >= finishAtNs) {
                    // Bounded by the device buffer, so a reader slower than real time still ends.
                    repeat(rec.capacityBytes / bytes.size + 1) {
                        val n = rec.readAvailable(chunk)
                        if (n <= 0) return@Thread
                        deliver(n)
                    }
                    return@Thread
                }
                val n = try { rec.read(chunk) } catch (failure: Throwable) {
                    if (!capturing) break else throw failure
                }
                if (n < 0) break
                if (n == 0) continue
                deliver(n)
            }
        } catch (_: Throwable) {
        } finally {
            if (capturing && !stopping) onEnded?.let { runCatching(it) }
        }
    }.also { it.start() }

    fun pause() {
        val rec = record ?: return
        if (paused) return
        paused = true
        capturing = false
        rec.stop()
        thread?.join()
        thread = null
    }

    fun resume() {
        val rec = record ?: return
        if (!paused) return
        rec.start()
        paused = false
        capturing = true
        thread = read(rec)
    }

    fun stop(): ByteArray = stop(stopTailMs)

    private fun stop(tailMs: Long): ByteArray {
        val reader = thread
        if (tailMs > 0 && capturing && reader != null) {
            stopping = true
            finishAtNs = System.nanoTime() + tailMs * 1_000_000
            reader.join(tailMs + STOP_GRACE_MS)
        }
        capturing = false
        val rec = record
        var failure: Throwable? = null
        try { rec?.stop() } catch (e: Throwable) { failure = e }
        var released = false
        if (failure != null) try { rec?.release(); released = true } catch (_: Throwable) {}
        if (failure != null && !released) throw failure
        thread?.join()
        thread = null
        if (!released) try { rec?.release(); released = true } catch (e: Throwable) { if (failure == null) failure = e }
        if (released) record = null
        if (failure != null) {
            synchronized(buffer) { buffer.reset() }
            throw failure
        }
        return synchronized(buffer) { buffer.toByteArray().also { buffer.reset() } }
    }

    fun cancel() { stop(0).fill(0) }
}
