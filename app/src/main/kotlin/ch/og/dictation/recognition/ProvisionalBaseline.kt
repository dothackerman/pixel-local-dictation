package ch.og.dictation.recognition

import ch.og.dictation.dictionary.DictionaryModelUnavailable
import ch.og.dictation.dictionary.DictionarySnapshot
import java.io.File
import java.util.zip.ZipFile
import org.json.JSONObject

class ProvisionalBaseline private constructor(private val root: File, private val manifest: JSONObject,
    edited: DictionarySnapshot?) {
    companion object {
        private val ISSUE_REFERENCE = Regex("(#|issue-|/issues/)[1-9][0-9]*")
        private val MIN_CHUNK_SECONDS = 3f..20f
        private val BEAM_WIDTHS = 1..16
        private val THREADS = 1..8
        private const val VOICE_ACTIVITY_MODEL = "silero_vad.onnx"

        fun load(root: File, manifest: JSONObject, dictionary: DictionarySnapshot? = null): ProvisionalBaseline? {
            val selected = ProvisionalBaseline(root.canonicalFile, manifest, dictionary?.takeIf { it.edited })
            return selected.takeIf { it.provisioned() }
        }
    }

    val variant = Variant.parse(manifest.getJSONObject("variant"))
    private val userDictionary = edited?.takeIf { variant.isDictionary }
    private val candidateA = CandidateA.matches(variant, manifest.getString("model_sha256"))
    private val identity = if (candidateA) CandidateA.NAME else variant.name
    private val files = ArtifactFiles(root)
    private fun file(relative: String) = files.resolve(relative)
    val modelDirectory = file(manifest.getString("modelDirectory"))
    private val artifacts = manifest.getJSONObject("artifacts").let { o -> o.keys().asSequence().associateWith { o.getString(it) } }
    @Volatile private var verified = false
    private var buildHash: String? = null

    init {
        require(manifest.getInt("schema") == 1) { "unknown manifest schema" }
        require(ISSUE_REFERENCE.containsMatchIn(manifest.getString("decision"))) { "decision names no issue" }
        require(variant.cutting.minChunkS in MIN_CHUNK_SECONDS) { "cutting.min_chunk_s outside 3..20" }
        require(variant.decoding.maxActivePaths in BEAM_WIDTHS) { "decoding.max_active_paths outside 1..16" }
        require(variant.threads in THREADS) { "threads outside 1..8" }
        require(variant.runtime == Variant.Runtime() && variant.decoding.blankPenalty == 0f &&
            variant.cutting == Variant.HISTORICAL_INT8.cutting.copy(minChunkS = variant.cutting.minChunkS) &&
            variant.post == Variant.Post(skipSilentChunks = true)) { "manifest changes a setting that cannot be adopted" }
        require(candidateA || (!variant.name.startsWith(CandidateA.NAME) &&
            manifest.getString("configuration_sha256") != CandidateA.CONFIGURATION)) { "only Candidate A may carry its identity" }
        require(VOICE_ACTIVITY_MODEL in artifacts) { "manifest does not list $VOICE_ACTIVITY_MODEL" }
        require(!variant.isDictionary || artifacts[variant.hotwords.file] == manifest.getString("dictionary_sha256"))
        for ((path, digest) in artifacts) { file(path); require(digest.matches(Regex("[a-f0-9]{64}"))) }
    }

    private fun provisioned(): Boolean {
        if (!variant.isDictionary) return artifacts.keys.all { file(it).isFile }
        if (userDictionary != null) return true
        val tested = file(variant.hotwords.file)
        return tested.exists() && tested.readText().isNotBlank()
    }

    fun verify(apk: File) {
        verified = false
        for ((relative, digest) in artifacts) require(file(relative).isFile && ArtifactFiles.hash(file(relative)) == digest) {
            "provisional baseline artifact changed: $relative"
        }
        userDictionary?.verify()
        val models = modelDirectory.walkTopDown().filter { it.isFile }.map { it.relativeTo(root).invariantSeparatorsPath }.toSet()
        require(models == artifacts.keys.filter { it.startsWith(manifest.getString("modelDirectory") + "/") }.toSet()) { "unfrozen model files" }
        ZipFile(apk).use { zip ->
            val natives = zip.entries().asSequence().filter { it.name.startsWith("lib/") && it.name.endsWith(".so") }
                .associate { it.name to ArtifactFiles.hash(zip.getInputStream(it)) }.toSortedMap()
            require(ArtifactFiles.inventoryHash(natives) == manifest.getString("runtime_sha256")) { "runtime differs from the manifest" }
        }
        buildHash = ArtifactFiles.hash(apk)
        verified = true
    }

    fun requireAvailable() {
        if (!artifacts.keys.all { file(it).isFile && file(it).length() > 0 }) throw DictionaryModelUnavailable()
    }

    fun verifyWithLoadedModel(source: ProvisionalBaseline) {
        require(source.verified && root == source.root && artifacts == source.artifacts && variant == source.variant &&
            manifest.getString("runtime_sha256") == source.manifest.getString("runtime_sha256")) { "different loaded model identity" }
        userDictionary?.verify()
        buildHash = source.buildHash
        verified = true
    }

    fun receipt() = JSONObject().also { result ->
        for (key in listOf("plan_sha256", "configuration_sha256", "model_sha256", "dictionary_sha256", "runtime_sha256", "historical_build_sha256", "decision"))
            if (manifest.has(key)) result.put(key, manifest.getString(key))
        val binding = if (userDictionary == null) "stream" else "user"
        result.put("baseline", if (variant.isDictionary) "$identity-$binding-dictionary" else identity).put("build_sha256", buildHash ?: JSONObject.NULL)
            .put("verified", verified).put("artifacts", JSONObject(artifacts))
        userDictionary?.let {
            result.put("dictionary_schema", 1)
                .put("tested_dictionary_sha256", manifest.getString("dictionary_sha256"))
                .put("dictionary_sha256", it.sha256)
                .put("configuration_sha256", ArtifactFiles.inventoryHash(mapOf(
                    "accepted_configuration" to manifest.getString("configuration_sha256"), "user_dictionary" to it.sha256)))
                .put("accuracy_validated", false)
        }
        if (!variant.isDictionary) return@also
        result.put("dictionary_binding", "per-stream-v1")
            .put("tested_configuration_sha256", manifest.getString("configuration_sha256"))
            .put("configuration_sha256", ArtifactFiles.inventoryHash(mapOf(
                "dictionary_configuration" to result.getString("configuration_sha256"), "dictionary_binding" to "per-stream-v1")))
    }
}
