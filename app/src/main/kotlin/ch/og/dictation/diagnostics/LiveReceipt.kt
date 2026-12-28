package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.BaselineIdentity
import ch.og.dictation.recognition.Variant
import ch.og.dictation.take.TakeReceipt

class LiveReceipt(private val variant: Variant, private val identity: () -> BaselineIdentity?) : TakeReceipt {
    override val recognizerLabel = variant.recognizerLabel
    fun read(): BaselineIdentity? = identity()?.recognizedBy(variant)
}
