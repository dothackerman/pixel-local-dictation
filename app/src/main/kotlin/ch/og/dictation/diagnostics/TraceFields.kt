package ch.og.dictation.diagnostics

sealed interface TraceDetail {
    data class FieldJudged(val sameField: Boolean, val typeNull: Boolean, val selValid: Boolean, val connectionChanged: Boolean) : TraceDetail
    data class CommitVerified(val verified: Boolean, val check: Int) : TraceDetail
    data class ChunkRecognized(val sampleStart: Long) : TraceDetail
}

enum class TracePhase(val wire: String) {
    SERVICE_CREATE("serviceCreate"),
    SERVICE_CREATE_SUPER_RETURNED("serviceCreateSuperReturned"),
    SERVICE_CREATE_END("serviceCreateEnd"),
    WARM_UP_RETURNED("warmUpReturned"),
    MODEL_READY("modelReady"),
    MODEL_FAILED("modelFailed"),
    INPUT_VIEW_CREATE_BEGIN("inputViewCreateBegin"),
    INPUT_VIEW_INFLATED("inputViewInflated"),
    INPUT_VIEW_CREATE_END("inputViewCreateEnd"),
    PANEL_REQUESTED("panelRequested"),
    PANEL_DRAW("panelDraw"),
    PRE_DRAW("preDraw"),
    COMPUTE_INSETS("computeInsets"),
    RECORDING_STARTED("recordingStarted"),
    RECORDING_FAILED("recordingFailed"),
    SCENARIO("scenario"),
    CAPTURE_START("captureStart"),
    FIRST_AUDIO("firstAudio"),
    CAPTURE_SAMPLE_ANCHOR("captureSampleAnchor"),
    CAPTURE_STOP_ANCHOR("captureStopAnchor"),
    CHUNK_READY("chunkReady"),
    CHUNK_ENQUEUE("chunkEnqueue"),
    CHUNK_WORKER_START("chunkWorkerStart"),
    CHUNK_WORKER_END("chunkWorkerEnd"),
    CHECKPOINT_QUEUED("checkpointQueued"),
    CHECKPOINT_DURABLE("checkpointDurable"),
    CHECKPOINT_FAILED("checkpointFailed"),
    STOP_REQUESTED("stopRequested"),
    PRODUCER_STOP("producerStop"),
    CAPTURE_STOPPED("captureStopped"),
    FINISH_CALL("finishCall"),
    FINISH_ENQUEUE("finishEnqueue"),
    FINISH_WORKER_START("finishWorkerStart"),
    FINISH_WORKER_END("finishWorkerEnd"),
    FINAL_READY("finalReady"),
    COMMIT_ACCEPTED("commitAccepted"),
    COMMIT_REJECTED("commitRejected"),
    RETURN_REQUESTED("returnRequested"),
    TAKE_ENDED("takeEnded"),
    ;

    companion object {
        fun of(wire: String) = entries.firstOrNull { it.wire == wire }
    }
}

data class PanelGeometry(
    val decorHeightPx: Int,
    val decorTopScreenPx: Int,
    val panelMeasuredHeightPx: Int?,
    val panelHeightPx: Int?,
    val panelWidthPx: Int?,
    val panelTopWindowPx: Int?,
    val panelTopScreenPx: Int?,
    val bannerVisible: Boolean,
    val contentTopInsetsPx: Int?,
    val visibleTopInsetsPx: Int?,
    val touchableInsets: Int?,
)
