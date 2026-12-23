package ch.og.dictation.recognition

internal object CandidateA {
    const val NAME = "candidate-a"
    const val CONFIGURATION = "b0fe65b5b968c4efae5f5f11518f86ff7e890768a8c0b57425e6485d750cbc12"
    private const val MODEL = "bdae7dbc6a196a146a85e9faa5e436a8327cb1868b0655f9f6e642285b41e4fd"
    private const val DICTIONARY = "079095f93d7a5a60046f432237a43314788b16d5af762505273e374fde537251"
    private const val VOICE_ACTIVITY = "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"
    private val SETTINGS = Variant(
        name = "candidate-a-score-1.5", model = "parakeet-v3-fp32", decoding = Variant.Decoding("modified_beam_search", 8),
        hotwords = Variant.Hotwords("issue11-dictionary.txt", 1.5f), post = Variant.Post(skipSilentChunks = true),
    )

    fun matches(variant: Variant, configuration: String, model: String, dictionary: String, voiceActivity: String) =
        variant.copy(description = "") == SETTINGS && configuration == CONFIGURATION && model == MODEL &&
            dictionary == DICTIONARY && voiceActivity == VOICE_ACTIVITY
}
