package ch.og.dictation.takerecord

import org.json.JSONObject

enum class TakeRecordOutcome(val recorded: String) { STOP("stop"), CANCEL("cancel"), DISCARD("discard") }

data class TakeRecord(
    val outcome: TakeRecordOutcome,
    val inserted: Boolean,
    val targetApp: TargetApp? = null,
    val durationSeconds: Double = 0.0,
    val pauseSeconds: List<Double> = emptyList(),
    val undecodedSeconds: Double? = null,
    val stopWaitSeconds: Double? = null,
    val language: TakeLanguage? = null,
    val configuration: ConfigurationLabel? = null,
)

fun interface TakeRecords {
    fun keep(record: TakeRecord, afterWriteAttempt: ((JSONObject) -> Unit)?)
}
