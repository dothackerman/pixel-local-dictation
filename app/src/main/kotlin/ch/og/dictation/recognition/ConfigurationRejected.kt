package ch.og.dictation.recognition

enum class Fault { UNKNOWN_KEY, SECTION_NOT_OBJECT, RETIRED_SETTING, UNSUPPORTED_SCHEMA, NOT_BOOLEAN, NO_UNIQUE_FILE }

class ConfigurationRejected(
    val fault: Fault,
    val subjects: List<String>,
    val directory: String = "",
    val listing: List<String> = emptyList(),
) : IllegalArgumentException("configuration rejected")
