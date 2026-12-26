package ch.og.dictation.export

import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.storage.Storage
import ch.og.dictation.storage.exportedCollectedTakes
import ch.og.dictation.storage.exportedTakeRecords
import ch.og.dictation.takerecord.recordFileMonth
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID
import java.util.concurrent.Callable
import java.util.concurrent.ExecutorService

sealed interface ExportOutcome {
    data class Moved(val records: Int, val takes: Int) : ExportOutcome
    data object Empty : ExportOutcome
    data object Failed : ExportOutcome
}

private const val PENDING = "exporting"
private const val UNFINISHED = ".part"
private val PAIR = listOf("wav", "json")

class Export(private val storage: Storage, private val recordThread: ExecutorService = HistoryIo.executor) {
    private val collected = CollectedTakeStore.of(storage)

    fun run(): ExportOutcome {
        val folder = storage.exportRoot ?: return ExportOutcome.Failed
        return try {
            val records = recordThread.submit(Callable { moveRecords(exportedTakeRecords(folder)) }).get()
            val takes = moveTakes(exportedCollectedTakes(folder))
            if (records == 0 && takes == 0) ExportOutcome.Empty else ExportOutcome.Moved(records, takes)
        } catch (e: Exception) {
            Diagnostics.log(LogEvent.EXPORT_FAILED, failure = e)
            ExportOutcome.Failed
        }
    }

    private fun moveRecords(to: File): Int {
        removeUnfinished(to)
        val root = storage.takeRecordsRoot
        val pending = File(root, PENDING)
        for (file in root.listFiles().orEmpty().filter { it.isFile && recordFileMonth(it.name) != null }) {
            pending.mkdirs()
            move(file, File(pending, "${file.nameWithoutExtension}-${UUID.randomUUID()}.jsonl"))
        }
        return pending.listFiles().orEmpty().sumOf { collected.unlessDeleted { moveRecordFile(it, to) } ?: 0 }
    }

    private fun moveRecordFile(file: File, to: File): Int {
        val read = file.readBytes()
        val lines = read.copyOf(read.lastIndexOf('\n'.code.toByte()) + 1)
        if (lines.isNotEmpty()) {
            val target = freeOrCopy({ File(to, "${file.nameWithoutExtension}$it.jsonl") }) { sameBytes(it, lines) }
            if (!target.exists()) {
                to.mkdirs()
                val part = File(to, target.name + UNFINISHED)
                write(part, lines)
                move(part, target)
            }
        }
        Files.delete(file.toPath())
        return lines.count { it == '\n'.code.toByte() }
    }

    private fun moveTakes(to: File): Int {
        removeUnfinished(to)
        return listOfNotNull(storage.recordingsRoot, storage.earlierRecordingsRoot).sumOf { from ->
            val names = from.listFiles().orEmpty().filter { it.extension in PAIR }.map { it.nameWithoutExtension }
            names.distinct().count { name -> collected.unlessDeleted { moveTake(from, name, to) } == true }
        }
    }

    private fun moveTake(from: File, name: String, to: File): Boolean {
        val sources = PAIR.map { File(from, "$name.$it") }.filter { it.isFile }
        if (sources.isEmpty()) return false
        val target = freeOrCopy({ File(to, "$name$it") }) { holds(it, sources) }
        if (!target.exists()) {
            if (sources.size < PAIR.size) return false
            val staging = File(to, target.name + UNFINISHED)
            staging.mkdirs()
            for (source in sources) write(File(staging, "${target.name}.${source.extension}"), source.readBytes())
            move(staging, target)
        }
        sources.forEach { Files.delete(it.toPath()) }
        return true
    }

    private fun holds(folder: File, sources: List<File>): Boolean =
        PAIR.all { File(folder, "${folder.name}.$it").isFile } &&
            sources.all { sameBytes(File(folder, "${folder.name}.${it.extension}"), it.readBytes()) }

    private fun freeOrCopy(named: (String) -> File, isCopy: (File) -> Boolean): File =
        generateSequence(1) { it + 1 }.map { named(if (it == 1) "" else "-$it") }.first { !it.exists() || isCopy(it) }

    private fun sameBytes(file: File, bytes: ByteArray) = file.isFile && file.readBytes().contentEquals(bytes)

    private fun removeUnfinished(folder: File) {
        folder.listFiles()?.filter { it.name.endsWith(UNFINISHED) }?.forEach { it.deleteRecursively() }
    }

    private fun write(file: File, bytes: ByteArray) {
        FileOutputStream(file).use { it.write(bytes); it.fd.sync() }
    }

    private fun move(from: File, to: File) {
        Files.move(from.toPath(), to.toPath(), StandardCopyOption.ATOMIC_MOVE)
    }
}
