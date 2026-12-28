package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.BaselineIdentity
import ch.og.dictation.recognition.Variant
import ch.og.dictation.take.TakeReceipt
import ch.og.dictation.takerecord.ConfigurationLabel

class LiveReceipt(private val variant: Variant, private val identity: () -> BaselineIdentity?) : TakeReceipt {
    override val configuration = ConfigurationLabel.of(variant)
    fun read(): BaselineIdentity? = identity()?.recognizedBy(variant)
}
