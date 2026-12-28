package ch.og.dictation.collectedtake

import ch.og.dictation.takerecord.TakeRecord
import ch.og.dictation.takerecord.TakeRecordOutcome
import ch.og.dictation.takerecord.TargetApp
import org.json.JSONObject

fun mayBeCollected(record: TakeRecord, retentionEligible: Boolean, interrupted: Boolean): Boolean =
    record.outcome == TakeRecordOutcome.STOP && record.inserted && record.targetApp != TargetApp.PRIVATE &&
        retentionEligible && !interrupted

class CollectionCandidate(
    private val pcm: ByteArray,
    private val transcript: String,
    private val retentionEligible: Boolean,
    private val interrupted: Boolean,
    private val collected: CollectedTakes,
) {
    fun keeperFor(record: TakeRecord): ((JSONObject) -> Unit)? {
        if (!mayBeCollected(record, retentionEligible, interrupted)) {
            pcm.fill(0)
            return null
        }
        return { line -> collected.keep(pcm, transcript, line) }
    }
}
