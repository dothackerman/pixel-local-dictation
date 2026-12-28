package ch.og.dictation.recognition

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class VariantTest {
    @Test fun emptyObjectIsTheShippedPipeline() {
        assertEquals(Variant.HISTORICAL_INT8, Variant.parse("{}"))
        assertEquals(Variant.HISTORICAL_INT8, Variant.parse("""{"schema": 1, "name": "baseline", "family": "parakeet", "threads": 4}"""))
    }

    @Test fun valuesOverrideDefaultsSectionBySection() {
        val v = Variant.parse("""{"name": "w", "family": "parakeet", "model": "parakeet",
            "cutting": {"min_chunk_s": 10, "vad_max_speech_s": 15, "max_chunk_s": 26}, "post": {"seam_capitalize": true}}""")
        assertEquals("parakeet", v.family)
        assertEquals(10f, v.cutting.minChunkS)
        assertEquals(26f, v.cutting.maxChunkS)
        assertEquals(0.4f, v.cutting.padS)
        assertEquals(true, v.post.seamCapitalize)
    }

    @Test fun unknownKeysAreRejectedBecauseTheSchemaIsClosed() {
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"dictionary": ["x"]}""") }
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"hotwords": ["x"]}""") }
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"cutting": {"overlap_s": 1}}""") }
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"schema": 5}""") }
    }

    @Test fun dictionaryRules() {
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"hotwords": {"file": "dictionary.txt"}}""") }
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"hotwords": {"file": "../x.txt"}, "decoding": {"method": "modified_beam_search"}}""") }
        assertThrows(IllegalArgumentException::class.java) { Variant.parse("""{"family": "whisper", "model": "x", "cutting": {"max_chunk_s": 26}, "hotwords": {"file": "d.txt"}}""") }
        val v = Variant.parse("""{"hotwords": {"file": "dictionary.txt", "score": 2.0}, "decoding": {"method": "modified_beam_search"}, "post": {"skip_silent_chunks": true}}""")
        assertEquals(true, v.isDictionary)
        assertEquals(true, v.post.skipSilentChunks)
        assertEquals(Variant.HISTORICAL_INT8, Variant.parse("""{"schema": 1}"""))
    }

    @Test fun candidateAsLabelIsPinned() {
        val manifest = JSONObject(File("src/main/res/raw/candidate_a.json").readText())
        assertEquals("parakeet-v3-fp32 family=parakeet decoding=modified_beam_search beam=8 dictionary=1.5 sherpa-onnx-1.13.8 fingerprint=71e515d7",
            Variant.parse(manifest.getJSONObject("variant")).recognizerLabel)
    }

    @Test fun variantsThatDifferOnlyInThreadsCarryDifferentLabels() {
        assertNotEquals(Variant(threads = 4).recognizerLabel, Variant(threads = 2).recognizerLabel)
        assertEquals(Variant(threads = 2).recognizerLabel, Variant(threads = 2).recognizerLabel)
    }

    @Test fun aDifferenceInAnyOneFieldChangesTheLabel() {
        val base = Variant()
        val others = with(base) {
            listOf(
                copy(name = "x"), copy(description = "x"), copy(family = "x"), copy(model = "x"), copy(threads = 2),
                copy(runtime = runtime.copy(modelArena = false)), copy(runtime = runtime.copy(modelPattern = false)),
                copy(decoding = decoding.copy(method = "x")), copy(decoding = decoding.copy(maxActivePaths = 5)),
                copy(decoding = decoding.copy(blankPenalty = 1f)),
                copy(hotwords = hotwords.copy(file = "x.txt")), copy(hotwords = hotwords.copy(score = 2f)),
                copy(cutting = cutting.copy(minChunkS = 1f)), copy(cutting = cutting.copy(padS = 1f)),
                copy(cutting = cutting.copy(minSilenceS = 1f)), copy(cutting = cutting.copy(minSpeechS = 1f)),
                copy(cutting = cutting.copy(vadMaxSpeechS = 1f)), copy(cutting = cutting.copy(maxChunkS = 26f)),
                copy(post = post.copy(swissSs = false)), copy(post = post.copy(seamCapitalize = true)),
                copy(post = post.copy(skipSilentChunks = true)),
            )
        }
        assertEquals(others.size + 1, (others + base).map { it.recognizerLabel }.toSet().size)
    }

    @org.junit.Test fun allocationSettingsAreExplicitAndStrict() {
        val v = Variant.parse("""{"schema":4,"runtime":{"model_arena":false,"lid_pattern":true}}""")
        assertEquals(false, v.runtime.modelArena)
        assertEquals(true, v.runtime.modelPattern)
        assertThrows(IllegalArgumentException::class.java) {
            Variant.parse("""{"runtime":{"lid_pattern":false}}""")
        }
        assertThrows(IllegalArgumentException::class.java) {
            Variant.parse("""{"runtime":{"model_arena":"false"}}""")
        }
    }
}
