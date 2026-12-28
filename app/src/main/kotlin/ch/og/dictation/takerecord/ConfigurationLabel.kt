package ch.og.dictation.takerecord

import ch.og.dictation.recognition.Variant

class ConfigurationLabel private constructor(val recorded: String) {
    companion object {
        fun of(variant: Variant) = ConfigurationLabel(variant.recognizerLabel)
    }
}
