package ch.og.dictation.takerecord

import java.io.File
import java.time.Clock
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import org.json.JSONObject

private val MONTH = DateTimeFormatter.ofPattern("yyyy-MM")

class TakeRecordStore(private val root: File, private val clock: Clock) : TakeRecords {
    override fun keep(record: TakeRecord) {
        val hour = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.HOURS)
        val line = JSONObject()
        for (field in TakeRecordField.entries) line.put(field.key, field.value(record, hour) ?: JSONObject.NULL)
        root.mkdirs()
        File(root, "take-records-${MONTH.format(hour)}.jsonl").appendText("$line\n")
    }
}
