package ch.og.dictation.diagnostics

import ch.og.dictation.take.TakeReceipt
import org.json.JSONObject

class LiveReceipt(override val recognizerLabel: String, private val identity: () -> JSONObject?) : TakeReceipt {
    fun read(): JSONObject? = identity()?.put("recognizer", recognizerLabel)
}
