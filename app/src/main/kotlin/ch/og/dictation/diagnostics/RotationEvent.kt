package ch.og.dictation.diagnostics

/** Only fixed event names and boolean state may leave the process. No editor data is accepted. */
enum class RotationEvent {
    SERVICE_CREATE, SERVICE_ATTACH, SERVICE_DESTROY, VIEW_CREATE, INPUT_START, INPUT_VIEW_START,
    INPUT_VIEW_FINISH, INPUT_FINISH, CONFIGURATION, WINDOW_SHOWN, WINDOW_HIDDEN,
    SCREEN_OFF, INPUT_START_DONE, INPUT_VIEW_START_DONE, INPUT_VIEW_FINISH_DONE, INPUT_FINISH_DONE, CONFIGURATION_DONE, CAPTURE_START, CAPTURE_STARTED, STOP_REQUESTED, CAPTURE_STOPPED,
    CANCEL_REQUESTED, CAPTURE_CANCELLED, TAKE_ENDED, COMMIT_ATTEMPT, COMMIT_ACCEPTED,
    COMMIT_REJECTED, COMMIT_REFUSED_INACTIVE, CAPTURE_INTERRUPTED, CAPTURE_FAILED, CAPTURE_RELEASED, CAPTURE_NOT_ACQUIRED,
    TERMINAL_COMPLETED, TERMINAL_CANCELLED, TERMINAL_INPUT_CHANGED, TERMINAL_FAILED,
    TERMINAL_COMMIT_REJECTED,
    /** Display listener callback for the default display (trace only). */
    DISPLAY_CHANGED,
    /** First draw of a newly created panel view. */
    PANEL_DRAWN,
    /** Written by the automated probe: it requested a new orientation for its own editor. */
    PROBE_ROTATE_REQUESTED,
    /** Written by the automated probe: our active recording's silenced state (flag) changed. */
    PROBE_RECORDING_STATE,
    /** The take's final text is decoded (before History staging and dispatch); no text is traced. */
    FINAL_READY,
    /** A rotation hold began (the editor lost the panel without the owner leaving). */
    HOLD_ENTERED,
    /** The hold ended because Android silenced the capture while the panel was away. */
    HOLD_SILENCED,
    /** The hold ended because the panel did not return within the gap. */
    HOLD_GAP_EXPIRED,
    /** The panel stayed visible after the rotation; the hold is over and the take goes on. */
    HOLD_SETTLED,
    /** Cancel while recording: the take's platform recording stopped (inline choice open). */
    CAPTURE_PAUSED,
    /** Continue recording: the same take's platform recording started again. */
    CAPTURE_RESUMED,
    /** An input started during a hold of this take; the detail says whether it is the take's field (booleans only). */
    FIELD_JUDGED,
    /** The read-back after a write on a held take; the detail says whether it passed and which check (ints/booleans only). */
    COMMIT_VERIFIED,
}
