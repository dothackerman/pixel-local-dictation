package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.take.TakeOutcome
import ch.og.dictation.wiring
import ch.og.dictation.take.TakeResult
import android.content.Context
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import org.json.JSONObject

class BenchmarkStore(
    private val dir: File,
    private val savesRecordings: Boolean,
) {
    companion object {
        private const val KEY_ENABLED = "benchmark"

        fun shouldSave(enabled: Boolean, result: TakeResult): Boolean =
            enabled && result.retentionEligible && !result.interrupted && result.outcome !in setOf(TakeOutcome.CANCELLED, TakeOutcome.INPUT_CHANGED)

        fun recordingEnabled(optIn: Boolean, liveReceipt: Boolean): Boolean = optIn && !liveReceipt

        fun of(context: Context) = context.wiring.storage.let { BenchmarkStore(it.recordingsRoot, it.savesRecordings) }

        fun isEnabled(context: Context): Boolean =
            context.wiring.storage.let { it.savesRecordings && it.settings.flag(KEY_ENABLED) }

        fun setEnabled(context: Context, enabled: Boolean) = context.wiring.storage.settings.setFlag(KEY_ENABLED, enabled)

        fun timestamp(now: Date = Date()): String =
            SimpleDateFormat("yyyyMMdd-HHmmss-SSS", Locale.ROOT).format(now)

        fun receipt(app: String?, pcm: ByteArray, result: TakeResult, recognizer: String?): String {
            fun ms(from: TracePhase, to: TracePhase): Long {
                val start = result.eventsNs[from]
                val end = result.eventsNs[to]
                return if (start != null && end != null) (end - start) / 1_000_000 else 0
            }
            return JSONObject()
                .put("app", app)
                .put("recognizer", recognizer ?: JSONObject.NULL)
                .put("text", result.text ?: JSONObject.NULL)
                .put("audioSeconds", pcm.size / 2.0 / SAMPLE_RATE)
                .put("recordingMs", ms(TracePhase.CAPTURE_START, TracePhase.STOP_REQUESTED))
                .put("stopToFinalMs", ms(TracePhase.STOP_REQUESTED, TracePhase.FINAL_READY))
                .put("timingProtocol", "dictation-session-v1")
                .put("eventsNs", JSONObject(result.eventsNs.mapKeys { it.key.wire }))
                .put("outcome", result.outcome.name)
                .put("commitAccepted", result.commitAccepted ?: JSONObject.NULL)
                .put("returnAccepted", result.returnAccepted ?: JSONObject.NULL)
                .toString(2)
        }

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

    fun save(pcm: ByteArray, sampleRate: Int, json: String, name: String = timestamp()): String {
        check(savesRecordings) { "this build saves no recordings" }
        dir.mkdirs()
        File(dir, "$name.wav").writeBytes(wav(pcm, sampleRate))
        File(dir, "$name.json").writeText(json)
        return name
    }

    fun saveIfEligible(enabled: Boolean, result: TakeResult, pcm: ByteArray, sampleRate: Int, json: String): String? =
        if (savesRecordings && shouldSave(enabled, result)) save(pcm, sampleRate, json) else null

    fun takeCount(): Int = dir.listFiles { f -> f.name.endsWith(".wav") }?.size ?: 0

    fun deleteAll(): Boolean = !dir.exists() || dir.deleteRecursively()
}