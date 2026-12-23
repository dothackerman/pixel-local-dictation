package ch.og.dictation.collectedtake

import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.takerecord.TakeRecordField
import ch.og.dictation.wiring
import android.content.Context
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import org.json.JSONObject

class CollectedTakeStore(
    private val dir: File,
    private val savesRecordings: Boolean,
) : CollectedTakes {
    companion object {
        fun collects(context: Context): Boolean =
            context.wiring.storage.savesRecordings && context.wiring.engine.liveReceipt() == null

        fun of(context: Context) = context.wiring.storage.let { CollectedTakeStore(it.recordingsRoot, it.savesRecordings) }

        fun timestamp(now: Date = Date()): String =
            SimpleDateFormat("yyyyMMdd-HHmmss-SSS", Locale.ROOT).format(now)

        fun sidecar(transcript: String, takeRecord: JSONObject): String = JSONObject()
            .put("text", transcript)
            .put("configuration", takeRecord.get(TakeRecordField.CONFIGURATION.key))
            .put("takeRecord", takeRecord)
            .toString(2)

        fun wav(pcm: ByteArray, sampleRate: Int): ByteArray {
            val b = ByteBuffer.allocate(44 + pcm.size).order(ByteOrder.LITTLE_ENDIAN)
            b.put("RIFF".toByteArray(Charsets.US_ASCII)).putInt(36 + pcm.size)
            b.put("WAVE".toByteArray(Charsets.US_ASCII))
            b.put("fmt ".toByteArray(Charsets.US_ASCII)).putInt(16)
            b.putShort(1).putShort(1).putInt(sampleRate).putInt(sampleRate * 2).putShort(2).putShort(16)
            b.put("data".toByteArray(Charsets.US_ASCII)).putInt(pcm.size)
            b.put(pcm)
            return b.array()
        }
    }

    fun save(pcm: ByteArray, transcript: String, takeRecord: JSONObject, name: String = timestamp()): String {
        check(savesRecordings) { "this build saves no recordings" }
        dir.mkdirs()
        File(dir, "$name.wav").writeBytes(wav(pcm, SAMPLE_RATE))
        File(dir, "$name.json").writeText(sidecar(transcript, takeRecord))
        return name
    }

    override fun keep(pcm: ByteArray, transcript: String, takeRecord: JSONObject) {
        try {
            save(pcm, transcript, takeRecord)
            Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVED)
        } catch (e: Exception) {
            Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVE_FAILED, failure = e)
        } finally {
            pcm.fill(0)
        }
    }

    fun takeCount(): Int = dir.listFiles { f -> f.name.endsWith(".wav") }?.size ?: 0

    fun deleteAll(): Boolean = !dir.exists() || dir.deleteRecursively()
}
