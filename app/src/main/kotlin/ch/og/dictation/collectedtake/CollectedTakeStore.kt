package ch.og.dictation.collectedtake

import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.storage.Preferences
import ch.og.dictation.storage.Storage
import ch.og.dictation.storage.exportedCollectedTakes
import ch.og.dictation.takerecord.TakeRecordField
import ch.og.dictation.wiring
import android.content.Context
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.atomic.AtomicLong
import org.json.JSONObject

class CollectedTakeStore(
    private val dir: File,
    private val state: Preferences,
    private val exportRoot: () -> File?,
    private val earlier: File? = null,
) : CollectedTakes {
    companion object {
        private const val OPT_IN = "collect_takes"

        private val lock = Any()

        private val deletions = AtomicLong()

        fun collects(context: Context): Boolean {
            val storage = context.wiring.storage
            val store = of(storage)
            return (storage.collectsWithoutOptIn || store.optedIn) && !store.full() &&
                context.wiring.engine.liveReceipt() == null
        }

        fun of(storage: Storage) =
            CollectedTakeStore(storage.recordingsRoot, storage.collectionState, { storage.exportRoot },
                storage.earlierRecordingsRoot)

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

    private val deletionsBefore = deletions.get()

    var optedIn: Boolean
        get() = state.flag(OPT_IN)
        set(on) = state.setFlag(OPT_IN, on)

    val stateReadable: Boolean get() = state.readable

    fun <T> unlessDeleted(action: () -> T): T? = synchronized(lock) {
        if (deletions.get() != deletionsBefore) null else action()
    }

    fun fill(group: CollectionGroup): Int = if (stateReadable) state.number(group.name) else TAKES_PER_GROUP

    fun full(): Boolean = CollectionGroup.entries.all { fill(it) >= TAKES_PER_GROUP }

    fun save(pcm: ByteArray, transcript: String, takeRecord: JSONObject, name: String = timestamp()): String? =
        unlessDeleted {
            val group = CollectionGroup.of(takeRecord)
            val kept = fill(group)
            if (kept >= TAKES_PER_GROUP) return@unlessDeleted null
            check(storeFill(group, kept + 1)) { "the fill level could not be stored" }
            var saved = false
            try {
                writePair(pcm, transcript, takeRecord, name)
                saved = true
            } finally {
                if (!saved) storeFill(group, kept)
            }
            name
        }

    private fun storeFill(group: CollectionGroup, fill: Int): Boolean = state.setNumber(group.name, fill)

    private fun writePair(pcm: ByteArray, transcript: String, takeRecord: JSONObject, name: String) {
        dir.mkdirs()
        removeBrokenSaves()
        val audio = File(dir, "$name.wav.part").apply { writeBytes(wav(pcm, SAMPLE_RATE)) }
        val description = File(dir, "$name.json.part").apply { writeText(sidecar(transcript, takeRecord)) }
        putInPlace(description, sidecarFile(name))
        putInPlace(audio, audioFile(name))
    }

    private fun audioFile(name: String) = File(dir, "$name.wav")

    private fun sidecarFile(name: String) = File(dir, "$name.json")

    private fun putInPlace(part: File, file: File) {
        Files.move(part.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE)
    }

    private fun files(folder: File = dir): List<File> = folder.listFiles()?.filter { it.isFile }.orEmpty()

    private fun folders(): List<File> = listOfNotNull(dir, earlier)

    fun moveEarlierRecordings() = synchronized(lock) {
        val left = earlier?.takeIf { it.isDirectory } ?: return
        dir.mkdirs()
        val here = dir.list().orEmpty().groupBy(::takeName)
        val moved = left.listFiles()?.groupBy { takeName(it.name) }?.map { (name, parts) ->
            (name !in here || onlyTheAudioMoved(here.getValue(name), parts)) && parts.sortedByDescending { it.extension }.all(::moveHere)
        }
        left.delete()
        if (moved == null || false in moved) Diagnostics.log(LogEvent.EARLIER_RECORDING_NOT_MOVED)
    }

    private fun onlyTheAudioMoved(here: List<String>, left: List<File>) =
        here.singleOrNull()?.endsWith(".wav") == true && left.singleOrNull()?.extension == "json"

    private fun takeName(fileName: String) = fileName.substringBefore('.')

    private fun moveHere(file: File) = runCatching { Files.move(file.toPath(), File(dir, file.name).toPath()) }.isSuccess

    private fun removeBrokenSaves() {
        files().filter {
            when (it.extension) {
                "part" -> true
                "json" -> !audioFile(it.nameWithoutExtension).isFile
                else -> false
            }
        }.forEach { it.delete() }
    }

    override fun keep(pcm: ByteArray, transcript: String, takeRecord: JSONObject) {
        try {
            if (save(pcm, transcript, takeRecord) != null) Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVED)
        } catch (e: Exception) {
            Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVE_FAILED, failure = e)
        } finally {
            pcm.fill(0)
        }
    }

    fun keepsFiles(): Boolean = folders().any { files(it).isNotEmpty() } || keepsExportedTakes()

    private fun keepsExportedTakes(): Boolean =
        exportRoot()?.let { root -> exportedCollectedTakes(root).walk().any { it.isFile } } == true

    fun takeCount(): Int = folders().sumOf { folder ->
        files(folder).count { it.extension == "wav" && File(folder, "${it.nameWithoutExtension}.json").isFile }
    }

    fun deleteCollectedTakes(): Boolean = synchronized(lock) {
        deletions.incrementAndGet()
        val gone = (folders() + exportRoot()?.let(::exportedCollectedTakes)).map { it != null && (!it.exists() || it.deleteRecursively()) }.all { it }
        gone && state.discardUnreadable() && CollectionGroup.entries.map { storeFill(it, 0) }.all { it }
    }
}
