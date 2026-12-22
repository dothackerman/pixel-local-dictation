package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.BaselineIdentity
import ch.og.dictation.take.TakeReceipt

class LiveReceipt(val read: () -> BaselineIdentity?) : TakeReceipt
