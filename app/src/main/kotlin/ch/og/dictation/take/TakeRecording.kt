package ch.og.dictation.take

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.takerecord.ConfigurationLabel
import ch.og.dictation.takerecord.TakeLanguage
import ch.og.dictation.takerecord.TakeRecord
import ch.og.dictation.takerecord.TakeRecordOutcome
import ch.og.dictation.takerecord.TargetApp

fun takeRecordOf(
    result: TakeResult, stopPressed: Boolean, inserted: Boolean, targetApp: TargetApp?, configuration: ConfigurationLabel?,
): TakeRecord {
    fun seconds(samples: Long) = samples.toDouble() / SAMPLE_RATE
    val outcome = when {
        result.outcome == TakeOutcome.CANCELLED -> TakeRecordOutcome.DISCARD
        stopPressed -> TakeRecordOutcome.STOP
        else -> TakeRecordOutcome.CANCEL
    }
    val stopped = result.eventsNs[TracePhase.STOP_REQUESTED]
    val committed = result.eventsNs[TracePhase.COMMIT_ACCEPTED] ?: result.eventsNs[TracePhase.COMMIT_REJECTED]
    return TakeRecord(
        outcome = outcome,
        inserted = inserted,
        targetApp = targetApp,
        durationSeconds = seconds(result.audio.samples),
        pauseSeconds = result.audio.pauses.map(::seconds),
        undecodedSeconds = result.audio.undecodedAtStop?.takeIf { stopPressed }?.let(::seconds),
        stopWaitSeconds = if (inserted && stopped != null && committed != null) (committed - stopped) / 1e9 else null,
        language = TakeLanguage.of(result.text),
        configuration = configuration,
    )
}
