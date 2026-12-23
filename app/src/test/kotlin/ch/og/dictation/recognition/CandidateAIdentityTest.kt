package ch.og.dictation.recognition

import ch.og.dictation.candidateAManifest
import ch.og.dictation.rehashModel
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

class CandidateAIdentityTest {
    private val lab = Files.createTempDirectory("candidate-a-identity").toFile()
    private val encoder = "models/parakeet-v3-fp32/encoder.onnx"
    private val other = "2".repeat(64)

    @Before fun provision() { File(lab, "issue11-dictionary.txt").writeText("synthetic term\n") }

    @After fun remove() { lab.deleteRecursively() }

    private fun candidateA(change: JSONObject.() -> Unit = {}) = JSONObject(candidateAManifest()).apply(change)

    private fun JSONObject.variant() = getJSONObject("variant")

    private fun JSONObject.artifacts() = getJSONObject("artifacts")

    private fun baseline(manifest: JSONObject) = ProvisionalBaseline.load(lab, manifest)!!.receipt().json().getString("baseline")

    private fun refusal(manifest: JSONObject) =
        assertThrows(IllegalArgumentException::class.java) { ProvisionalBaseline.load(lab, manifest) }.message

    private val lookAlikes = mapOf<String, JSONObject.() -> Unit>(
        "another name" to { variant().put("name", "copy") },
        "another configuration hash" to { put("configuration_sha256", "1".repeat(64)) },
        "another tested Dictionary" to { artifacts().put("issue11-dictionary.txt", other); put("dictionary_sha256", other) },
        "another voice activity model" to { artifacts().put("silero_vad.onnx", other) },
        "other model files" to { artifacts().put(encoder, other); rehashModel() },
        "other settings" to { variant().getJSONObject("decoding").put("max_active_paths", 4) },
    )

    @Test fun theRecordedManifestIsCandidateA() {
        assertEquals("candidate-a-stream-dictionary", baseline(candidateA()))
    }

    @Test fun aLookAlikeThatStillClaimsCandidateAIsRefused() {
        for ((difference, change) in lookAlikes) {
            assertEquals(difference, "only Candidate A may carry its identity", refusal(candidateA(change)))
        }
    }

    @Test fun aLookAlikeUnderItsOwnNameAndHashIsNotCandidateA() {
        for ((difference, change) in lookAlikes) {
            val manifest = candidateA {
                change()
                variant().put("name", "own")
                put("configuration_sha256", "3".repeat(64))
            }
            assertEquals(difference, "own-stream-dictionary", baseline(manifest))
        }
    }

    @Test fun aModelHashThatIsNotTheListedModelFilesIsRefused() {
        val changes = mapOf<String, JSONObject.() -> Unit>(
            "changed file" to { artifacts().put(encoder, other) },
            "added file" to { artifacts().put("models/parakeet-v3-fp32/encoder.int8.onnx", other) },
            "removed file" to { artifacts().remove(encoder) },
        )
        for ((difference, change) in changes) {
            assertEquals(difference, "model_sha256 does not match the listed model files", refusal(candidateA(change)))
        }
    }
}
