package ch.og.dictation.recognition

import ch.og.dictation.BuildConfig

fun recognizerLabel(v: Variant): String {
    val beam = v.decoding.maxActivePaths.takeIf { v.decoding.method == "modified_beam_search" } ?: "none"
    val dictionary = v.hotwords.score.takeIf { v.isDictionary } ?: "none"
    return "${v.model} family=${v.family} decoding=${v.decoding.method} beam=$beam dictionary=$dictionary " +
        "sherpa-onnx-${BuildConfig.SHERPA_ONNX_VERSION}"
}
