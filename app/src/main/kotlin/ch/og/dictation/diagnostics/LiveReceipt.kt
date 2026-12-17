package ch.og.dictation.diagnostics

import ch.og.dictation.take.TakeReceipt
import org.json.JSONObject

class LiveReceipt(val read: () -> JSONObject?) : TakeReceipt
