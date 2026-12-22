package ch.og.dictation.diagnostics

import ch.og.dictation.take.TakeReceipt
import org.json.JSONObject

class LiveReceipt(override val recognizer: String, val read: () -> JSONObject?) : TakeReceipt
