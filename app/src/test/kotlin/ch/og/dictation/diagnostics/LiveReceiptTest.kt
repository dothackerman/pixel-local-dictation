package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.ProvisionalBaseline
import ch.og.dictation.recognition.Variant
import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class LiveReceiptTest {
    @get:Rule val lab = TemporaryFolder()

    @Test fun theIdentityCarriesTheLabelOfTheVariantItsTakeCaptured() {
        lab.newFile("issue11-dictionary.txt").writeText("Original\n")
        val manifest = JSONObject(File("src/main/res/raw/candidate_a.json").readText())
        val baseline = requireNotNull(ProvisionalBaseline.load(lab.root, manifest)).receipt()

        val identity = LiveReceipt(Variant.HISTORICAL_INT8) { baseline }.read()!!.json()

        assertEquals("parakeet-v3-matmul8 family=parakeet decoding=greedy_search beam=none dictionary=none sherpa-onnx-1.13.8 fingerprint=56811e53",
            identity.getString("recognizer"))
        assertEquals("the identity keeps what it said", baseline.json().keys().asSequence().toSet() + "recognizer",
            identity.keys().asSequence().toSet())
        assertEquals("candidate-a-stream-dictionary", identity.getString("baseline"))
        assertNull(LiveReceipt(Variant.HISTORICAL_INT8) { null }.read())
    }
}
