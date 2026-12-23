package ch.og.dictation.takerecord

import java.io.File
import java.io.RandomAccessFile
import java.time.Clock
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.concurrent.Executor
import org.json.JSONObject

private val MONTH = DateTimeFormatter.ofPattern("yyyy-MM")

class TakeRecordStore(
    private val root: File,
    private val clock: Clock,
    private val io: Executor,
    private val onFailure: (Exception) -> Unit,
) {
    fun takeStarting(): TakeRecords {
        val hour = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.HOURS)
        return TakeRecords { record, written ->
            io.execute {
                val line = try { serialised(record, hour) } catch (e: Exception) { onFailure(e); return@execute }
                try { append(line, hour) } catch (e: Exception) { onFailure(e) }
                written?.invoke(line)
            }
        }
    }

    private fun serialised(record: TakeRecord, hour: OffsetDateTime) = JSONObject().also { line ->
        for (field in TakeRecordField.entries) line.put(field.key, field.value(record, hour) ?: JSONObject.NULL)
    }

    private fun append(line: JSONObject, hour: OffsetDateTime) {
        root.mkdirs()
        RandomAccessFile(File(root, "take-records-${MONTH.format(hour)}.jsonl"), "rw").use { file ->
            val end = file.endOfLastWholeLine()
            file.setLength(end)
            file.seek(end)
            file.write("$line\n".toByteArray())
        }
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
