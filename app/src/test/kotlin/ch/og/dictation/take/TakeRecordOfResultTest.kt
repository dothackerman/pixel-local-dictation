package ch.og.dictation.take

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.takerecord.TakeRecordOutcome
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TakeRecordOfResultTest {
    private val result = TakeResult(TakeOutcome.COMPLETED, "words",
        mapOf(TracePhase.STOP_REQUESTED to 5_000_000_000L, TracePhase.COMMIT_ACCEPTED to 6_500_000_000L),
        commitAccepted = true,
        audio = TakeAudio(samples = 40_000, pauses = listOf(12_800L, 20_000L), undecodedAtStop = 8_000))

    private fun record(result: TakeResult = this.result, stopPressed: Boolean = true, inserted: Boolean = true) =
        takeRecordOf(result, stopPressed, inserted, targetApp = null, configuration = null)

    @Test fun lengthsAreSecondsOfAudio() {
        val record = record()
        assertEquals(2.5, record.durationSeconds, 0.0)
        assertEquals(listOf(0.8, 1.25), record.pauseSeconds)
        assertEquals(0.5, record.undecodedSeconds!!, 0.0)
    }

    @Test fun theStopWaitRunsFromStopToTheCommitThatInsertedTheText() {
        assertEquals(1.5, record().stopWaitSeconds!!, 0.0)
        val confirmedLate = result.copy(commitAccepted = false, eventsNs = mapOf(
            TracePhase.STOP_REQUESTED to 5_000_000_000L, TracePhase.COMMIT_REJECTED to 7_000_000_000L))
        assertEquals(2.0, record(confirmedLate).stopWaitSeconds!!, 0.0)
    }

    @Test fun aTakeWhoseTextWasNotInsertedHasNoStopWait() {
        assertNull(record(inserted = false).stopWaitSeconds)
    }

    @Test fun aTakeThatEndedWithoutStopHasNothingLeftToDecodeAtStop() {
        val record = record(stopPressed = false, inserted = false)
        assertEquals(TakeRecordOutcome.CANCEL, record.outcome)
        assertNull(record.undecodedSeconds)
        assertNull(record.stopWaitSeconds)
    }
}
