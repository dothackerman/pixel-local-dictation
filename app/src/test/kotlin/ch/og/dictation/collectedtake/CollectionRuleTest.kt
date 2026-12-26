package ch.og.dictation.collectedtake

import ch.og.dictation.take.EditorRetention
import ch.og.dictation.takerecord.TakeRecord
import ch.og.dictation.takerecord.TakeRecordOutcome
import ch.og.dictation.takerecord.TargetApp
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CollectionRuleTest {
    private val stopped = TakeRecord(TakeRecordOutcome.STOP, inserted = true)

    private data class End(val record: TakeRecord, val retentionEligible: Boolean = true, val interrupted: Boolean = false)

    @Test fun eachOfTheseAloneKeepsAnEndedTakeFromBeingCollected() {
        val ends = linkedMapOf(
            "nothing against it" to End(stopped),
            "cancelled, not stopped" to End(stopped.copy(outcome = TakeRecordOutcome.CANCEL)),
            "discarded, not stopped" to End(stopped.copy(outcome = TakeRecordOutcome.DISCARD)),
            "insertion rejected" to End(stopped.copy(inserted = false)),
            "private target" to End(stopped.copy(targetApp = TargetApp.PRIVATE)),
            "History not allowed for the field" to End(stopped, retentionEligible = false),
            "interrupted, also during an accepted commit" to End(stopped, interrupted = true),
            "rotated onto a field that cannot be classified" to
                End(stopped, retentionEligible = !EditorRetention.UNCLASSIFIABLE.excludesSettledTake),
        )
        assertEquals(listOf("nothing against it"),
            ends.filterValues { mayBeCollected(it.record, it.retentionEligible, it.interrupted) }.keys.toList())
    }

    @Test fun theAudioOfARefusedTakeIsWipedAndThatOfAnAllowedOneIsKept() {
        val kept = mutableListOf<String>()
        fun candidate(pcm: ByteArray) = CollectionCandidate(pcm, "words", retentionEligible = true, interrupted = false,
            collected = { audio, text, _ -> kept += "$text ${audio.toList()}" })
        val refused = byteArrayOf(1, 2)
        assertNull(candidate(refused).keeperFor(stopped.copy(inserted = false)))
        assertArrayEquals(ByteArray(2), refused)
        requireNotNull(candidate(byteArrayOf(3, 4)).keeperFor(stopped))(JSONObject())
        assertEquals(listOf("words [3, 4]"), kept)
    }
}
