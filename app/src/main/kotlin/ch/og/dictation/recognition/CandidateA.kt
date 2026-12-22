package ch.og.dictation.recognition

internal object CandidateA {
    const val NAME = "candidate-a"
    const val CONFIGURATION = "b0fe65b5b968c4efae5f5f11518f86ff7e890768a8c0b57425e6485d750cbc12"
    private const val MODEL = "bdae7dbc6a196a146a85e9faa5e436a8327cb1868b0655f9f6e642285b41e4fd"
    private val SETTINGS = Variant(
        name = "", model = "parakeet-v3-fp32", decoding = Variant.Decoding("modified_beam_search", 8),
        hotwords = Variant.Hotwords("issue11-dictionary.txt", 1.5f), post = Variant.Post(skipSilentChunks = true),
    )

    fun matches(variant: Variant, modelSha256: String) =
        variant.copy(name = "", description = "") == SETTINGS && modelSha256 == MODEL
}
