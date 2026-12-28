package ch.og.dictation.recognition

import ch.og.dictation.BuildConfig
import org.json.JSONObject

data class Variant(
    val name: String = "baseline",
    val description: String = "",
    val family: String = "parakeet",
    val model: String = "parakeet-v3-matmul8",
    val threads: Int = 4,
    val runtime: Runtime = Runtime(),
    val decoding: Decoding = Decoding(),
    val hotwords: Hotwords = Hotwords(),
    val cutting: Cutting = Cutting(),
    val post: Post = Post(),
) {
    data class Runtime(val modelArena: Boolean = true, val modelPattern: Boolean = true)
    data class Decoding(val method: String = "greedy_search", val maxActivePaths: Int = 4, val blankPenalty: Float = 0f)
    data class Hotwords(val file: String = "", val score: Float = 1.5f)
    data class Cutting(
        val minChunkS: Float = 20f, val padS: Float = 0.4f, val minSilenceS: Float = 0.8f,
        val minSpeechS: Float = 0.25f, val vadMaxSpeechS: Float = 20f, val maxChunkS: Float = 0f,
    )
    data class Post(val swissSs: Boolean = true, val seamCapitalize: Boolean = false, val skipSilentChunks: Boolean = false)

    val isDictionary: Boolean get() = hotwords.file.isNotEmpty()

    val recognizerLabel: String get() {
        val beam = decoding.maxActivePaths.takeIf { decoding.method == "modified_beam_search" } ?: "none"
        val dictionary = hotwords.score.takeIf { isDictionary } ?: "none"
        return "$model family=$family decoding=${decoding.method} beam=$beam dictionary=$dictionary " +
            "sherpa-onnx-${BuildConfig.SHERPA_ONNX_VERSION} fingerprint=$fingerprint"
    }

    private val fingerprint: String get() {
        val fields = listOf(
            name, description, family, model, threads,
            runtime.modelArena, runtime.modelPattern,
            decoding.method, decoding.maxActivePaths, decoding.blankPenalty.toBits(),
            hotwords.file, hotwords.score.toBits(),
            cutting.minChunkS.toBits(), cutting.padS.toBits(), cutting.minSilenceS.toBits(),
            cutting.minSpeechS.toBits(), cutting.vadMaxSpeechS.toBits(), cutting.maxChunkS.toBits(),
            post.swissSs, post.seamCapitalize, post.skipSilentChunks,
        )
        val rendering = fields.joinToString("") { "${it.toString().length}:$it" }
        return ArtifactFiles.hash(rendering.toByteArray()).take(8)
    }

    companion object {
        const val SCHEMA = 4
        val HISTORICAL_INT8 = Variant()
        val FAMILIES = setOf("parakeet")
        private val KEYS = mapOf(
            "" to setOf("schema", "name", "description", "family", "model", "threads", "runtime", "decoding", "whisper", "qwen3", "cohere", "lid", "hotwords", "cutting", "post"),
            "runtime" to setOf("model_arena", "model_pattern", "lid_arena", "lid_pattern", "profile"),
            "decoding" to setOf("method", "max_active_paths", "blank_penalty"),
            "whisper" to setOf("language", "tail_paddings"),
            "qwen3" to setOf("max_total_len", "max_new_tokens"),
            "cohere" to setOf("language", "use_punct", "use_itn"),
            "lid" to setOf("model", "probe_seconds", "fallback"),
            "hotwords" to setOf("file", "score"),
            "cutting" to setOf("min_chunk_s", "pad_s", "min_silence_s", "min_speech_s", "vad_max_speech_s", "max_chunk_s"),
            "post" to setOf("swiss_ss", "seam_capitalize", "skip_silent_chunks"),
        )

        fun parse(json: String): Variant = parse(JSONObject(json))

        fun parse(o: JSONObject): Variant {
            checkKeys(o, "")
            for (section in KEYS.keys.filter { it.isNotEmpty() }) {
                if (o.has(section) && o.opt(section) !is JSONObject) reject("variant section is not an object: $section")
                o.optJSONObject(section)?.let { checkKeys(it, section) }
            }
            val legacyDefaults = mapOf(
                "whisper" to mapOf("language" to "", "tail_paddings" to -1),
                "qwen3" to mapOf("max_total_len" to 1024, "max_new_tokens" to 256),
                "cohere" to mapOf("language" to "", "use_punct" to true, "use_itn" to true),
                "lid" to mapOf("model" to "", "probe_seconds" to 0.0, "fallback" to "en"),
            )
            for ((section, defaults) in legacyDefaults) {
                val obj = o.optJSONObject(section) ?: continue
                for ((key, expected) in defaults) if (obj.has(key)) {
                    val actual = obj.get(key)
                    val matches = if (actual is Number && expected is Number) actual.toDouble() == expected.toDouble() else actual == expected
                    if (!matches) reject("retired variant setting: $section.$key")
                }
            }
            val schema = o.optInt("schema", SCHEMA)
            if (schema !in 1..SCHEMA) reject("unsupported variant schema: $schema")
            val rt = o.optJSONObject("runtime") ?: JSONObject()
            fun runtimeBool(key: String): Boolean {
                if (!rt.has(key)) return key != "profile"
                if (rt.get(key) !is Boolean) reject("variant setting must be boolean: runtime.$key")
                return rt.getBoolean(key)
            }
            for (key in listOf("lid_arena", "lid_pattern", "profile")) {
                if (runtimeBool(key) != (key != "profile")) reject("retired variant setting: runtime.$key")
            }
            val d = o.optJSONObject("decoding") ?: JSONObject()
            val h = o.optJSONObject("hotwords") ?: JSONObject()
            val c = o.optJSONObject("cutting") ?: JSONObject()
            val p = o.optJSONObject("post") ?: JSONObject()
            val def = HISTORICAL_INT8
            fun JSONObject.f(key: String, default: Float) = optDouble(key, default.toDouble()).toFloat()
            val family = o.optString("family", def.family)
            val maxChunkS = c.f("max_chunk_s", def.cutting.maxChunkS)
            val v = Variant(
                name = o.optString("name", def.name),
                description = o.optString("description", def.description),
                family = family,
                model = o.optString("model", def.model),
                runtime = Runtime(runtimeBool("model_arena"), runtimeBool("model_pattern")),
                threads = o.optInt("threads", def.threads),
                decoding = Decoding(d.optString("method", def.decoding.method), d.optInt("max_active_paths", def.decoding.maxActivePaths),
                    d.f("blank_penalty", def.decoding.blankPenalty)),
                hotwords = Hotwords(h.optString("file", def.hotwords.file), h.f("score", def.hotwords.score)),
                cutting = Cutting(
                    c.f("min_chunk_s", def.cutting.minChunkS), c.f("pad_s", def.cutting.padS), c.f("min_silence_s", def.cutting.minSilenceS),
                    c.f("min_speech_s", def.cutting.minSpeechS), c.f("vad_max_speech_s", def.cutting.vadMaxSpeechS), maxChunkS),
                post = Post(p.optBoolean("swiss_ss", def.post.swissSs), p.optBoolean("seam_capitalize", def.post.seamCapitalize),
                    p.optBoolean("skip_silent_chunks", def.post.skipSilentChunks)),
            )
            v.validate()
            return v
        }

        private fun reject(detail: String): Nothing = throw ConfigurationRejected(detail)

        private fun checkKeys(o: JSONObject, section: String) {
            val unknown = o.keys().asSequence().filter { it !in KEYS.getValue(section) }.toList()
            if (unknown.isNotEmpty()) {
                val named = unknown.joinToString { if (section.isEmpty()) it else "$section.$it" }
                reject("unknown variant key: $named")
            }
        }
    }

    private fun validate() {
        require(family in FAMILIES) { "variant family not supported" }
        require(threads in 1..8) { "threads must be 1..8" }
        require(decoding.method in setOf("greedy_search", "modified_beam_search")) { "decoding.method" }
        require(decoding.maxActivePaths in 1..32) { "decoding.max_active_paths must be 1..32" }
        with(cutting) {
            require(minChunkS >= 0 && padS >= 0 && minSilenceS >= 0 && minSpeechS >= 0 && vadMaxSpeechS >= 0 && maxChunkS >= 0) { "cutting values must not be negative" }
            require(maxChunkS == 0f || maxChunkS >= minChunkS) { "cutting.max_chunk_s must be 0 or at least min_chunk_s" }
        }
        if (isDictionary) {
            require(!hotwords.file.contains('/') && !hotwords.file.contains('\\') && hotwords.file.endsWith(".txt")) { "hotwords.file is a plain .txt file name" }
            if (family == "parakeet") require(decoding.method == "modified_beam_search") { "parakeet hotwords need modified_beam_search" }
            require(hotwords.score > 0f && hotwords.score <= 10f) { "hotwords.score must be in (0, 10]" }
        }
    }
}
