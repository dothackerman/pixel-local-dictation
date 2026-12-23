package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.ConfigurationRejected

object LabFailure {
    fun reason(failure: Throwable): String = (detail(failure) ?: failure.message.orEmpty()).lineSequence().first()

    fun text(failure: Throwable): String = listOfNotNull(failure.toString(), detail(failure)).joinToString(": ")

    private fun detail(failure: Throwable): String? = generateSequence(failure) { it.cause }.take(16)
        .filterIsInstance<ConfigurationRejected>().firstOrNull()?.detail
}
