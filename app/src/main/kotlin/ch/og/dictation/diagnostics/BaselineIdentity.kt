package ch.og.dictation.diagnostics

import org.json.JSONObject

enum class Baseline(val wire: String) {
    USER_DICTIONARY("candidate-a-user-dictionary"),
    STREAM_DICTIONARY("candidate-a-stream-dictionary"),
}

data class BaselineIdentity(
    val baseline: Baseline, val verified: Boolean,
    val plan: OpaqueId, val configuration: OpaqueId, val testedConfiguration: OpaqueId, val model: OpaqueId,
    val dictionary: OpaqueId, val testedDictionary: OpaqueId, val runtime: OpaqueId, val artifacts: OpaqueId,
    val historicalBuild: OpaqueId, val build: OpaqueId?,
) {
    companion object {
        const val DECISION = "owner-accepted-stop-wait-issue-28"
        const val DICTIONARY_BINDING = "per-stream-v1"
    }

    fun json(): JSONObject = JSONObject()
        .put("plan_sha256", plan.toString()).put("configuration_sha256", configuration.toString())
        .put("model_sha256", model.toString()).put("dictionary_sha256", dictionary.toString())
        .put("runtime_sha256", runtime.toString()).put("historical_build_sha256", historicalBuild.toString())
        .put("decision", DECISION).put("baseline", baseline.wire).put("build_sha256", build?.toString() ?: JSONObject.NULL)
        .put("verified", verified).put("artifacts_sha256", artifacts.toString())
        .put("dictionary_binding", DICTIONARY_BINDING)
        .put("tested_configuration_sha256", testedConfiguration.toString())
        .also { row ->
            if (baseline == Baseline.USER_DICTIONARY) row.put("dictionary_schema", 1)
                .put("tested_dictionary_sha256", testedDictionary.toString()).put("accuracy_validated", false)
        }
}