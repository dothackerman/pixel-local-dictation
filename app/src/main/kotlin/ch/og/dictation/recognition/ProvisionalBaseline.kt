package ch.og.dictation.recognition

import ch.og.dictation.diagnostics.Baseline
import ch.og.dictation.diagnostics.BaselineIdentity
import ch.og.dictation.diagnostics.OpaqueId
import ch.og.dictation.dictionary.DictionaryModelUnavailable
import ch.og.dictation.dictionary.DictionarySnapshot
import java.io.File
import java.util.zip.ZipFile
import org.json.JSONObject

class ProvisionalBaseline private constructor(private val root: File, private val manifest: JSONObject,
    private val userDictionary: DictionarySnapshot? = null) {
    companion object {
        fun load(root: File, manifest: JSONObject, dictionary: DictionarySnapshot? = null): ProvisionalBaseline? {
            val selected = ProvisionalBaseline(root.canonicalFile, manifest, dictionary?.takeIf { it.edited })
            if (dictionary?.edited != true && (!selected.dictionary.exists() || selected.dictionary.readText().isBlank())) return null
            return selected
        }
    }

    val variant = Variant.parse(manifest.getJSONObject("variant"))
    private val files = ArtifactFiles(root)
    private fun file(relative: String) = files.resolve(relative)
    val modelDirectory = file(manifest.getString("modelDirectory"))
    private val dictionary = userDictionary?.file ?: file(variant.hotwords.file)
    private val artifacts = manifest.getJSONObject("artifacts").let { o -> o.keys().asSequence().associateWith { o.getString(it) } }
    @Volatile private var verified = false
    private var buildHash: String? = null

    init {
        require(manifest.getInt("schema") == 1 && manifest.getString("decision") == BaselineIdentity.DECISION)
        require(variant.model == "parakeet-v3-fp32" && variant.family == "parakeet" && variant.threads == 4 &&
            variant.decoding == Variant.Decoding("modified_beam_search", 8) &&
            variant.hotwords.score == 1.5f && variant.isDictionary && variant.runtime == Variant.Runtime() &&
            variant.cutting == Variant.HISTORICAL_INT8.cutting &&
            variant.post == Variant.Post(skipSilentChunks = true)) { "not the accepted Candidate A" }
        require(artifacts[variant.hotwords.file] == manifest.getString("dictionary_sha256"))
        for ((path, digest) in artifacts) { file(path); require(digest.matches(Regex("[a-f0-9]{64}"))) }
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
            require(ArtifactFiles.inventoryHash(natives) == manifest.getString("runtime_sha256")) { "runtime differs from tested A" }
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

    fun receipt(): BaselineIdentity {
        fun hash(key: String) = OpaqueId.sha256(manifest.getString(key))
        val tested = manifest.getString("configuration_sha256")
        val configured = userDictionary?.let {
            ArtifactFiles.inventoryHash(mapOf("accepted_configuration" to tested, "user_dictionary" to it.sha256))
        } ?: tested
        return BaselineIdentity(
            baseline = if (userDictionary != null) Baseline.USER_DICTIONARY else Baseline.STREAM_DICTIONARY,
            verified = verified,
            plan = hash("plan_sha256"),
            configuration = OpaqueId.sha256(ArtifactFiles.inventoryHash(mapOf(
                "dictionary_configuration" to configured, "dictionary_binding" to BaselineIdentity.DICTIONARY_BINDING))),
            testedConfiguration = hash("configuration_sha256"),
            model = hash("model_sha256"),
            dictionary = userDictionary?.let { OpaqueId.sha256(it.sha256) } ?: hash("dictionary_sha256"),
            testedDictionary = hash("dictionary_sha256"),
            runtime = hash("runtime_sha256"),
            artifacts = OpaqueId.sha256(ArtifactFiles.inventoryHash(artifacts)),
            historicalBuild = hash("historical_build_sha256"),
            build = buildHash?.let(OpaqueId::sha256),
        )
    }
}
