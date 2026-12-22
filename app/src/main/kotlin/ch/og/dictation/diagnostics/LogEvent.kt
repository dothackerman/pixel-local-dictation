package ch.og.dictation.diagnostics

enum class LogLevel { INFO, WARN, ERROR }

enum class LogEvent(val level: LogLevel) {
    NO_PREVIOUS_IME(LogLevel.WARN),
    INPUT_START(LogLevel.INFO),
    INPUT_VIEW_FINISHED(LogLevel.INFO),
    RECORDING_STARTED(LogLevel.INFO),
    TAKE_START_FAILED(LogLevel.ERROR),
    TAKE_FAILED(LogLevel.ERROR),
    TAKE_COMMIT_REJECTED(LogLevel.ERROR),
    TAKE_CANCELLED_BY_USER(LogLevel.INFO),
    HELD_TEXT_DISCARDED(LogLevel.INFO),
    COMMIT_REFUSED_INACTIVE(LogLevel.WARN),
    ROTATION_HOLD_ENTERED(LogLevel.INFO),
    ROTATION_HOLD_PANEL_DID_NOT_RETURN(LogLevel.INFO),
    ROTATION_HOLD_CAPTURE_SILENCED(LogLevel.INFO),
    AUTHORITY_WITHHELD(LogLevel.INFO),
    AUTHORITY_RETURNED(LogLevel.INFO),
    MODEL_LOADED(LogLevel.INFO),
    MODEL_LOAD_FAILED(LogLevel.ERROR),
    CHUNK_DECODED(LogLevel.INFO),
    COLLECTED_TAKE_SAVED(LogLevel.INFO),
    COLLECTED_TAKE_SAVE_FAILED(LogLevel.ERROR),
    LAB_RECEIPTS_ROTATED(LogLevel.WARN),
    LAB_RECEIPT_UNAVAILABLE(LogLevel.ERROR),
    STARTUP_RECEIPT_ROW_FAILED(LogLevel.ERROR),
}

enum class LogKey(val wire: String) {
    RESTARTING("restarting"),
    FINISHING_INPUT("finishingInput"),
    TAKE_ACTIVE("takeActive"),
    DURATION_MS("durationMs"),
    AUDIO_MS("audioMs"),
    PID("pid"),
}

class LogFact private constructor(val rendered: String) {
    constructor(key: LogKey, value: Boolean) : this("${key.wire}=$value")
    constructor(key: LogKey, value: Int) : this("${key.wire}=$value")
    constructor(key: LogKey, value: Long) : this("${key.wire}=$value")
    constructor(key: LogKey, value: OpaqueId) : this("${key.wire}=$value")
}
