package ch.og.dictation

import ch.og.dictation.recognition.ArtifactFiles
import java.io.File
import org.json.JSONObject

fun candidateAManifest(): String = File("src/test/golden/manifest/candidate_a.json").readText()

fun JSONObject.rehashModel() = apply {
    val artifacts = getJSONObject("artifacts")
    val folder = getString("modelDirectory") + "/"
    put("model_sha256", ArtifactFiles.inventoryHash(
        artifacts.keys().asSequence().filter { it.startsWith(folder) }.associateWith { artifacts.getString(it) }))
}

fun JSONObject.asSynthetic() = apply {
    getJSONObject("variant").put("name", "synthetic")
    put("configuration_sha256", "1".repeat(64))
    rehashModel()
}
