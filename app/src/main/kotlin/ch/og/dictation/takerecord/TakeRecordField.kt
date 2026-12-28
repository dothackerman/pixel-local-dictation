package ch.og.dictation.takerecord

import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import org.json.JSONArray

private const val SCHEMA_VERSION = "dictation.usage/1"
private const val MONTHS = 3

enum class TakeRecordField(
    val key: String,
    val unit: String?,
    val keptMonths: Int,
    val question: String,
    val value: (TakeRecord, OffsetDateTime) -> Any?,
) {
    SCHEMA("schema", null, MONTHS, "Which layout does this line have?", { _, _ -> SCHEMA_VERSION }),
    TIME("time", null, MONTHS, "In which hour did the Take start?",
        { _, hour -> DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(hour) }),
    DURATION("take.duration", "s", MONTHS, "How long are real Takes?",
        { record, _ -> record.durationSeconds }),
    PAUSE_COUNT("take.pause.count", "{pause}", MONTHS, "How often does a Take pause?",
        { record, _ -> record.pauseSeconds.size }),
    PAUSE_DURATIONS("take.pause.durations", "s", MONTHS, "How long are the pauses a Take can be cut at?",
        { record, _ -> JSONArray(record.pauseSeconds) }),
    LANGUAGE("language", null, MONTHS,
        "Which language was dictated? Written only when clear: at least two different listed words of one language " +
            "and none of the other, else null. A discarded Take has none.",
        { record, _ -> record.language?.recorded }),
    TARGET_APP("take.target_app", null, MONTHS, "Which apps are dictated into?",
        { record, _ -> record.targetApp?.recorded }),
    STOP_WAIT("take.stop_wait.duration", "s", MONTHS, "How long is the Stop wait?",
        { record, _ -> record.stopWaitSeconds }),
    UNDECODED_AUDIO("take.undecoded_audio.duration", "s", MONTHS,
        "How much audio was left to decode at Stop, audio captured after Stop included?",
        { record, _ -> record.undecodedSeconds }),
    OUTCOME("take.outcome", null, MONTHS, "How did the Take end?", { record, _ -> record.outcome.recorded }),
    INSERTED("take.insertion.succeeded", null, MONTHS, "Did the text reach the field?", { record, _ -> record.inserted }),
    CONFIGURATION("take.configuration", null, MONTHS, "Which configuration ran, so Stop waits are never pooled?",
        { record, _ -> record.configuration?.recorded }),
}
