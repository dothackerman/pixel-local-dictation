package ch.og.dictation.takerecord

import java.io.File
import java.io.RandomAccessFile
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.time.Clock
import java.time.OffsetDateTime
import java.time.YearMonth
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.UUID
import java.util.concurrent.Executor
import org.json.JSONObject

private val MONTH_FILE = DateTimeFormatter.ofPattern("'take-records-'uuuu-MM'.jsonl'")
private val KEPT_MONTHS = TakeRecordField.entries.minOf { it.keptMonths }.toLong()

private val WAITING_FILE = Regex("(.+)-[0-9a-f-]{36}(\\.jsonl)")

private fun recordFileMonth(name: String): YearMonth? = runCatching { YearMonth.parse(name, MONTH_FILE) }.getOrNull()

private fun waitingFileMonth(name: String): YearMonth? =
    WAITING_FILE.matchEntire(name)?.let { recordFileMonth(it.groupValues[1] + it.groupValues[2]) }

private fun newWaitingName(monthFile: File) = "${monthFile.nameWithoutExtension}-${UUID.randomUUID()}.${monthFile.extension}"

private fun waitingFolder(root: File) = File(root, "exporting")

fun setAsideRecordFiles(root: File): List<File> {
    val waiting = waitingFolder(root)
    for (file in root.listFiles().orEmpty().filter { it.isFile && recordFileMonth(it.name) != null }) {
        waiting.mkdirs()
        Files.move(file.toPath(), File(waiting, newWaitingName(file)).toPath(), StandardCopyOption.ATOMIC_MOVE)
    }
    return waiting.listFiles().orEmpty().toList()
}

class TakeRecordStore(
    private val root: File,
    private val clock: Clock,
    private val io: Executor,
    private val onWriteFailure: (Exception) -> Unit,
    private val onRemovalFailure: (Exception) -> Unit,
) {
    fun takeStarting(): TakeRecords {
        val hour = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.HOURS)
        return TakeRecords { record, afterWriteAttempt ->
            io.execute {
                val line = try { serialised(record, hour) } catch (e: Exception) { onWriteFailure(e); return@execute }
                val appended = try { append(line, hour); true } catch (e: Exception) { onWriteFailure(e); false }
                if (appended) removeMonthsBefore(YearMonth.from(hour).minusMonths(KEPT_MONTHS))
                afterWriteAttempt?.invoke(line)
            }
        }
    }

    private fun serialised(record: TakeRecord, hour: OffsetDateTime) = JSONObject().also { line ->
        for (field in TakeRecordField.entries) line.put(field.key, field.value(record, hour) ?: JSONObject.NULL)
    }

    private fun append(line: JSONObject, hour: OffsetDateTime) {
        root.mkdirs()
        RandomAccessFile(File(root, MONTH_FILE.format(hour)), "rw").use { file ->
            val end = file.endOfLastWholeLine()
            file.setLength(end)
            file.seek(end)
            file.write("$line\n".toByteArray())
        }
    }

    private fun removeMonthsBefore(oldestKept: YearMonth) {
        removeMonthsBefore(oldestKept, root, ::recordFileMonth)
        val waiting = waitingFolder(root)
        if (waiting.exists()) removeMonthsBefore(oldestKept, waiting, ::waitingFileMonth)
    }

    private fun removeMonthsBefore(oldestKept: YearMonth, folder: File, monthOf: (String) -> YearMonth?) {
        try {
            Files.newDirectoryStream(folder.toPath()).use { files ->
                for (file in files) {
                    val month = monthOf(file.fileName.toString()) ?: continue
                    if (month >= oldestKept) continue
                    try { Files.delete(file) } catch (e: Exception) { onRemovalFailure(e) }
                }
            }
        } catch (e: Exception) { onRemovalFailure(e) }
    }
}

private fun RandomAccessFile.endOfLastWholeLine(): Long {
    var end = length()
    while (end > 0) {
        seek(end - 1)
        if (read() == '\n'.code) break
        end--
    }
    return end
}
