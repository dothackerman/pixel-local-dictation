package ch.og.dictation.recognition

import ch.og.dictation.dictionary.DictionaryStore
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Test

class AdmissibleManifestTest {
    private val lab = Files.createTempDirectory("admissible").toFile()
    private val apk = File(lab, "test.apk")

    @After fun remove() { lab.deleteRecursively() }

    private fun candidateA() = JSONObject(File("src/main/res/raw/candidate_a.json").readText())

    private fun provisioned(change: JSONObject.() -> Unit = {}): JSONObject {
        val manifest = candidateA()
        val artifacts = manifest.getJSONObject("artifacts")
        for (path in artifacts.keys().asSequence().toList()) {
            val file = File(lab, path).apply { parentFile!!.mkdirs(); writeText("synthetic $path\n") }
            artifacts.put(path, ArtifactFiles.hash(file))
        }
        manifest.put("dictionary_sha256", artifacts.getString("issue11-dictionary.txt"))
        val native = byteArrayOf(1, 2, 3)
        ZipOutputStream(apk.outputStream()).use { zip ->
            zip.putNextEntry(ZipEntry("lib/arm64-v8a/runtime.so")); zip.write(native); zip.closeEntry()
        }
        manifest.put("runtime_sha256", ArtifactFiles.inventoryHash(mapOf("lib/arm64-v8a/runtime.so" to ArtifactFiles.hash(native))))
        return manifest.apply(change)
    }

    private fun JSONObject.variant() = getJSONObject("variant")

    private fun otherConfiguration() = provisioned {
        put("decision", "#157")
        put("configuration_sha256", "1".repeat(64))
        remove("plan_sha256")
        remove("historical_build_sha256")
        variant().put("name", "beam4-chunk5")
        variant().getJSONObject("decoding").put("max_active_paths", 4)
        variant().getJSONObject("cutting").put("min_chunk_s", 5.0)
    }

    @Test fun anotherAdmissibleManifestLoadsAndItsReceiptNamesItsOwnConfiguration() {
        val selected = ProvisionalBaseline.load(lab, otherConfiguration())!!
        selected.verify(apk)
        assertEquals(5f, selected.variant.cutting.minChunkS)
        assertEquals(4, selected.variant.decoding.maxActivePaths)
        val receipt = selected.receipt()
        assertTrue(receipt.getBoolean("verified"))
        assertEquals("beam4-chunk5-stream-dictionary", receipt.getString("baseline"))
        assertEquals("#157", receipt.getString("decision"))
        assertEquals("1".repeat(64), receipt.getString("tested_configuration_sha256"))
        assertFalse(receipt.toString().contains("candidate-a"))
        assertFalse(receipt.has("plan_sha256"))
    }

    private fun refused(manifest: JSONObject) =
        assertThrows(IllegalArgumentException::class.java) { ProvisionalBaseline.load(lab, manifest) }.message

    private fun adopting(change: JSONObject.() -> Unit) = provisioned {
        put("configuration_sha256", "1".repeat(64))
        variant().put("name", "other")
        change()
    }

    @Test fun aManifestMustNameTheIssueThatAdoptedIt() {
        for (decision in listOf("", "owner-said-so", "issue-", "#0")) {
            assertEquals("decision names no issue", refused(provisioned { put("decision", decision) }))
        }
        for (decision in listOf("#157", "owner-accepted-issue-184")) {
            ProvisionalBaseline.load(lab, provisioned { put("decision", decision) })!!.verify(apk)
        }
    }

    @Test fun minimumChunkLengthOutsideThreeToTwentySecondsIsRefused() {
        for (seconds in listOf(3.0, 20.0)) {
            assertNotNull(ProvisionalBaseline.load(lab, adopting { variant().getJSONObject("cutting").put("min_chunk_s", seconds) }))
        }
        for (seconds in listOf(2.9, 20.1)) {
            assertEquals("cutting.min_chunk_s outside 3..20", refused(adopting {
                variant().getJSONObject("cutting").put("min_chunk_s", seconds) }))
        }
    }

    @Test fun beamWidthOutsideOneToSixteenIsRefused() {
        for (beam in listOf(1, 16)) {
            assertNotNull(ProvisionalBaseline.load(lab, adopting { variant().getJSONObject("decoding").put("max_active_paths", beam) }))
        }
        assertEquals("decoding.max_active_paths outside 1..16", refused(adopting {
            variant().getJSONObject("decoding").put("max_active_paths", 17) }))
        assertEquals("decoding.max_active_paths must be 1..32", refused(adopting {
            variant().getJSONObject("decoding").put("max_active_paths", 0) }))
    }

    @Test fun threadCountOutsideOneToEightIsRefused() {
        for (threads in listOf(1, 8)) {
            assertNotNull(ProvisionalBaseline.load(lab, adopting { variant().put("threads", threads) }))
        }
        for (threads in listOf(0, 9)) {
            assertEquals("threads must be 1..8", refused(adopting { variant().put("threads", threads) }))
        }
    }

    @Test fun anUnknownSchemaIsRefused() {
        assertEquals("unknown manifest schema", refused(provisioned { put("schema", 2) }))
        assertEquals("variant schema 5 not supported, this app knows 4", refused(provisioned { variant().put("schema", 5) }))
    }

    @Test fun aWrongArtifactHashIsRefused() {
        val selected = ProvisionalBaseline.load(lab, otherConfiguration())!!
        File(lab, "models/parakeet-v3-fp32/encoder.onnx").appendText("tampered")
        assertThrows(IllegalArgumentException::class.java) { selected.verify(apk) }
        assertFalse(selected.receipt().getBoolean("verified"))
    }

    @Test fun aWrongRuntimeHashIsRefused() {
        val selected = ProvisionalBaseline.load(lab, provisioned { put("runtime_sha256", "0".repeat(64)) })!!
        assertEquals("runtime differs from the manifest", assertThrows(IllegalArgumentException::class.java) { selected.verify(apk) }.message)
    }

    @Test fun aModelFileTheManifestDoesNotListIsRefused() {
        val selected = ProvisionalBaseline.load(lab, otherConfiguration())!!
        File(lab, "models/parakeet-v3-fp32/encoder.int8.onnx").writeText("unlisted")
        assertEquals("unfrozen model files", assertThrows(IllegalArgumentException::class.java) { selected.verify(apk) }.message)
    }

    @Test fun aNameOrConfigurationHashOfCandidateAOnOtherSettingsIsRefused() {
        val expected = "only Candidate A may carry its identity"
        assertEquals(expected, refused(provisioned { variant().getJSONObject("decoding").put("max_active_paths", 4) }))
        assertEquals(expected, refused(provisioned {
            variant().put("name", "beam4").getJSONObject("decoding").put("max_active_paths", 4) }))
    }

    @Test fun theManifestTheLaptopCommandPrintsLoadsAndVerifies() {
        for (path in listOf("models/parakeet-v3-fp32/encoder.onnx", "models/parakeet-v3-fp32/tokens.txt", "silero_vad.onnx", "dictionary.txt")) {
            File(lab, path).apply { parentFile!!.mkdirs(); writeText("synthetic $path\n") }
        }
        ZipOutputStream(apk.outputStream()).use { zip ->
            zip.putNextEntry(ZipEntry("lib/arm64-v8a/runtime.so")); zip.write(byteArrayOf(1, 2, 3)); zip.closeEntry()
        }
        val produced = JSONObject(File("src/test/golden/manifest/adopted.json").readText())
        val selected = ProvisionalBaseline.load(lab, produced)!!
        selected.verify(apk)
        assertEquals("beam4-chunk5-stream-dictionary", selected.receipt().getString("baseline"))
    }

    private fun greedy() = adopting {
        getJSONObject("artifacts").remove("issue11-dictionary.txt")
        remove("dictionary_sha256")
        variant().put("name", "greedy")
        variant().getJSONObject("decoding").put("method", "greedy_search")
        variant().getJSONObject("hotwords").put("file", "")
    }

    @Test fun aGreedyManifestWithoutADictionaryLoadsAndIgnoresTheOwnersDictionary() {
        val manifest = greedy()
        File(lab, "issue11-dictionary.txt").delete()
        val owners = DictionaryStore(File(lab, "user"), File(lab, "seed.txt")).prepare(listOf("Bärlauch"))
        for (dictionary in listOf(null, owners)) {
            val selected = ProvisionalBaseline.load(lab, manifest, dictionary)!!
            selected.verify(apk)
            val receipt = selected.receipt()
            assertEquals("greedy", receipt.getString("baseline"))
            assertEquals("1".repeat(64), receipt.getString("configuration_sha256"))
            assertFalse(receipt.has("dictionary_sha256"))
            assertFalse(receipt.has("dictionary_binding"))
        }
    }

    @Test fun aGreedyManifestWhoseModelIsNotOnThePhoneIsNotSelected() {
        val manifest = greedy()
        File(lab, "models/parakeet-v3-fp32/encoder.onnx").delete()
        assertNull(ProvisionalBaseline.load(lab, manifest))
    }

    @Test fun aDictionaryNeedsBeamSearch() {
        assertEquals("parakeet hotwords need modified_beam_search",
            refused(adopting { variant().getJSONObject("decoding").put("method", "greedy_search") }))
    }

    @Test fun theVoiceActivityModelMustBeListed() {
        assertEquals("manifest does not list silero_vad.onnx", refused(provisioned { getJSONObject("artifacts").remove("silero_vad.onnx") }))
    }
}
