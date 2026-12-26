package ch.og.dictation.recognition

import org.junit.Assert.assertEquals
import org.junit.Test

class SpeechPausesTest {
    private val pauses = SpeechPauses()

    @Test fun aPauseIsTheGapBetweenTwoSpeechSegments() {
        pauses.heard(1_600, 43_520)
        pauses.heard(61_000, 137_000)
        pauses.heard(145_000, 160_000)

        assertEquals(listOf(17_480L, 8_000L), pauses.lengths)
    }

    @Test fun silenceBeforeTheFirstSpeechAndSegmentsCutWithoutAGapAreNoPause() {
        pauses.heard(32_000, 352_000)
        pauses.heard(352_000, 400_000)

        assertEquals(emptyList<Long>(), pauses.lengths)
    }
}
