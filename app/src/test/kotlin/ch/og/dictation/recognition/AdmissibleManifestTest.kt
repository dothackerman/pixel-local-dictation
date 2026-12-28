package ch.og.dictation.recognition

import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.asSynthetic
import ch.og.dictation.candidateAManifest
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Test

class AdmissibleManifestTest {
    private val lab = Files.createTempDirectory("admissible").toFile()
    private val apk = File(lab, "test.apk")

    @After fun remove() { lab.deleteRecursively() }

    private fun candidateA() = JSONObject(candidateAManifest())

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
        return manifest.asSynthetic().apply(change)
    }

    private fun JSONObject.variant() = getJSONObject("variant")

    private fun otherConfiguration() = provisioned {
        put("decision", "#157")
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
        val receipt = selected.receipt().json()
        assertTrue(receipt.getBoolean("verified"))
        assertEquals("beam4-chunk5-stream-dictionary", receipt.getString("baseline"))
        assertEquals("#157", receipt.getString("decision"))
        assertEquals("1".repeat(64), receipt.getString("tested_configuration_sha256"))
        assertFalse(receipt.toString().contains("candidate-a"))
        assertFalse(receipt.has("plan_sha256"))
    }

    private fun refused(manifest: JSONObject) =
        assertThrows(IllegalArgumentException::class.java) { ProvisionalBaseline.load(lab, manifest) }
            .let { (it as? ConfigurationRejected)?.detail ?: it.message }

    @Test fun aManifestMustNameTheIssueThatAdoptedIt() {
        for (decision in listOf("", "owner-said-so", "issue-", "#0")) {
            assertEquals("decision names no issue", refused(provisioned { put("decision", decision) }))
        }
        for (decision in listOf("#157", "owner-accepted-issue-184")) {
            ProvisionalBaseline.load(lab, provisioned { put("decision", decision) })!!.verify(apk)
        }
    }

    @Test fun theSharedAdmissionCasesHoldHere() {
        val cases = JSONArray(File("src/test/golden/manifest/admission.json").readText())
        for (index in 0 until cases.length()) {
            val case = cases.getJSONObject(index)
            val set = case.getJSONObject("set")
            val manifest = provisioned {
                for (key in set.keys()) {
                    val section = key.substringBefore('.', "")
                    val target = if (section.isEmpty()) variant() else variant().getJSONObject(section)
                    target.put(key.substringAfter('.'), set.get(key))
                }
            }
            if (case.has("refusal")) {
                val message = refused(manifest).orEmpty()
                assertTrue("$set: $message", message.contains(case.getString("refusal")))
            } else assertNotNull("$set", ProvisionalBaseline.load(lab, manifest))
        }
    }

    @Test fun anUnknownSchemaIsRefused() {
        assertEquals("unknown manifest schema", refused(provisioned { put("schema", 2) }))
        assertEquals("unsupported variant schema: 5", refused(provisioned { variant().put("schema", 5) }))
    }

    @Test fun aWrongArtifactHashIsRefused() {
        val selected = ProvisionalBaseline.load(lab, otherConfiguration())!!
        File(lab, "models/parakeet-v3-fp32/encoder.onnx").appendText("tampered")
        assertThrows(IllegalArgumentException::class.java) { selected.verify(apk) }
        assertFalse(selected.receipt().json().getBoolean("verified"))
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
        assertEquals("beam4-chunk5-stream-dictionary", selected.receipt().json().getString("baseline"))
    }

    private fun greedy() = provisioned {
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
            val receipt = selected.receipt().json()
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

    @Test fun theShippedManifestIsAdmissible() {
        ProvisionalBaseline.load(lab, JSONObject(File("src/main/res/raw/adopted_configuration.json").readText()))
    }

    @Test fun theVoiceActivityModelMustBeListed() {
        assertEquals("manifest does not list silero_vad.onnx", refused(provisioned { getJSONObject("artifacts").remove("silero_vad.onnx") }))
    }
}
