package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.ConfigurationRejected
import ch.og.dictation.recognition.Fault

object LabFailure {
    fun reason(failure: Throwable): String = (detail(failure) ?: failure.message.orEmpty()).lineSequence().first()

    fun text(failure: Throwable): String = listOfNotNull(failure.toString(), detail(failure)).joinToString(": ")

    private fun detail(failure: Throwable): String? = generateSequence(failure) { it.cause }.take(16)
        .filterIsInstance<ConfigurationRejected>().firstOrNull()?.let(::described)

    private fun described(rejected: ConfigurationRejected): String {
        val what = when (rejected.fault) {
            Fault.UNKNOWN_KEY -> "unknown variant key"
            Fault.SECTION_NOT_OBJECT -> "variant section is not an object"
            Fault.RETIRED_SETTING -> "retired variant setting"
            Fault.UNSUPPORTED_SCHEMA -> "unsupported variant schema"
            Fault.NOT_BOOLEAN -> "variant setting must be boolean"
            Fault.NO_UNIQUE_FILE -> "no unique model file"
        }
        val where = if (rejected.directory.isEmpty()) "" else " in ${rejected.directory}: ${rejected.listing}"
        return "$what: ${rejected.subjects.joinToString()}$where"
    }
}
