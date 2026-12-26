package ch.og.dictation.take

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.history.HistoryDelivery
import ch.og.dictation.recognition.SAMPLE_RATE
import java.util.concurrent.Executor

interface TakeCapture {
    fun start(accept: (FloatArray) -> Unit)
    fun stop(done: (Result<ByteArray>) -> Unit)
    fun cancel(done: () -> Unit)
    fun cancelWithResult(done: (Result<Unit>) -> Unit) = cancel { done(Result.success(Unit)) }
    fun pause(): Unit = throw UnsupportedOperationException("pause")
    fun resume(): Unit = throw UnsupportedOperationException("resume")
}

class CaptureReleaseUnconfirmed : Exception()

interface TakeOutput {
    fun preview(text: String) {}
    fun preview(text: String, sourceEndSample: Long?) = preview(text)
    fun captureReleaseFailed() {}
    fun startHistory(eligible: Boolean) {}
    fun finishingHistory() {}
    fun commit(text: String): Boolean
    fun commit(text: String, allowed: () -> Boolean): Boolean = if (allowed()) commit(text) else false
    fun commitAttempted(): Boolean = true
    fun stage(text: String, retentionEligible: Boolean, ready: (saved: Boolean) -> Unit) = ready(false)
    fun stage(text: String, retentionEligible: Boolean, sourceEndSample: Long?, ready: (saved: Boolean) -> Unit) =
        stage(text, retentionEligible, ready)
    fun saveInterrupted(text: String, retentionEligible: Boolean, done: (Boolean) -> Unit) = done(false)
    fun receipt(status: HistoryDelivery) {}
    fun excludeHistory() {}
    fun discardStaged(done: (Boolean) -> Unit = {}) { done(true) }
    fun returnToKeyboard(): Boolean
    fun finished(result: TakeResult, pcm: ByteArray)
}

enum class DeliveryHold {
    ROTATION,
    FINISHING_CHOICE,
}

enum class TakeOutcome { COMPLETED, CANCELLED, INPUT_CHANGED, FAILED, COMMIT_REJECTED }

data class TakeAudio(
    val samples: Long = 0,
    val pauses: List<Long> = emptyList(),
    val undecodedAtStop: Long? = null,
)

data class TakeResult(
    val outcome: TakeOutcome,
    val text: String?,
    val eventsNs: Map<TracePhase, Long>,
    val commitAccepted: Boolean? = null,
    val returnAccepted: Boolean? = null,
    val failure: Throwable? = null,
    val retentionEligible: Boolean = true,
    val interrupted: Boolean = false,
    val historySaved: Boolean = false,
    val audio: TakeAudio = TakeAudio(),
)

class TakeSession internal constructor(
    private val capture: TakeCapture,
    private val output: TakeOutput,
    private val deliver: Executor,
    private val transcribe: (Executor, TimelineObserver?, (String, Long?) -> Unit) -> TakeTranscriber,
    private val timeline: TimelineObserver?,
    private val clock: () -> Long,
    retentionEligible: Boolean,
    private val releaseSegmenter: () -> Unit,
) {
    private var retentionEligible = retentionEligible
    private enum class State { NEW, RECORDING, DRAINING, FINISHING, COMPLETING, ENDED }
    @Volatile private var state = State.NEW
    private var take: TakeTranscriber? = null
    private var pcm = ByteArray(0)
    private var captureReleased = true
    private var cleaned = false
    private var terminal: TakeResult? = null
    private val deliveryHolds = java.util.EnumSet.noneOf(DeliveryHold::class.java)
    private val deliveryHeld: Boolean get() = deliveryHolds.isNotEmpty()
    private var pendingDelivery: String? = null
    private var dispatching = false
    private var invalidatedDuringDispatch = false
    private var deliberatelyCancelledDuringDispatch = false
    private var deferredDiscard: ((Boolean) -> Unit)? = null
    private val audioLock = Any()
    private var interrupted = false
    private var releaseNotice: (() -> Unit)? = null
    private var historySaved = false
    private var cancelling = false
    private var interruptionFailure: Throwable? = null
    private var staged = false
    private val events = linkedMapOf<TracePhase, Long>()
    private var capturedSamples = 0L
    private var decodedAtStop: Long? = null
    private var lastSampleAnchor = -SAMPLE_RATE.toLong()
    val active: Boolean get() = state != State.NEW && (state != State.ENDED || !captureReleased)

    private fun mark(phase: TracePhase) {
        val now = clock()
        synchronized(events) { events[phase] = now }
        timeline?.emit(TimelineEvent(phase, ns = now))
    }

    fun start() {
        check(state == State.NEW) { "a session can start only once" }
        state = State.RECORDING
        output.startHistory(retentionEligible)
        captureReleased = false
        try {
            take = transcribe(deliver, timeline) { text, sampleEnd ->
                if (active) {
                    synchronized(events) { if (TracePhase.PREVIEW_READY !in events) mark(TracePhase.PREVIEW_READY) }
                    output.preview(text, sampleEnd)
                }
            }
            mark(TracePhase.CAPTURE_START)
            capture.start { samples ->
                synchronized(audioLock) { if (!interrupted && (state == State.RECORDING || state == State.DRAINING)) {
                    val startSample = capturedSamples
                    capturedSamples += samples.size
                    if (capturedSamples - lastSampleAnchor >= SAMPLE_RATE) {
                        lastSampleAnchor = capturedSamples
                        timeline?.emit(TimelineEvent(TracePhase.CAPTURE_SAMPLE_ANCHOR, samples = samples.size,
                            sampleStart = startSample, sampleEnd = capturedSamples))
                    }
                    if (timeline != null && samples.isNotEmpty()) synchronized(events) {
                        if (TracePhase.FIRST_AUDIO !in events) mark(TracePhase.FIRST_AUDIO)
                    }
                    take?.feed(samples)
                } }
            }
        } catch (failure: Throwable) {
            cancelCapture()
            finish(TakeOutcome.FAILED, failure = failure)
        }
    }

    fun stop() {
        if (state != State.RECORDING) return
        paused = false
        state = State.DRAINING
        output.finishingHistory()
        synchronized(audioLock) {
            val now = clock()
            decodedAtStop = take?.decodedSamples
            synchronized(events) { events[TracePhase.STOP_REQUESTED] = now }
            timeline?.emit(TimelineEvent(TracePhase.STOP_REQUESTED, ns = now, sampleEnd = capturedSamples))
        }
        take?.timelineSnapshot(TracePhase.PRODUCER_STOP)
        try {
            capture.stop { result ->
                deliver.execute {
                    if (result.exceptionOrNull() is CaptureReleaseUnconfirmed) {
                        if (!captureReleased) {
                            if (state != State.ENDED) finish(TakeOutcome.FAILED, failure = CaptureReleaseUnconfirmed())
                            output.captureReleaseFailed()
                        }
                        return@execute
                    }
                    if (state != State.DRAINING) {
                        result.getOrNull()?.fill(0)
                        captureReleased = true
                        releaseNotice?.also { releaseNotice = null; it() }
                        cleanup()
                    } else {
                        captureReleased = true
                        releaseNotice?.also { releaseNotice = null; it() }
                        result.fold({ audio ->
                            pcm = audio
                            timeline?.emit(TimelineEvent(TracePhase.CAPTURE_STOP_ANCHOR, sampleEnd = synchronized(audioLock) { capturedSamples }))
                            mark(TracePhase.CAPTURE_STOPPED)
                            state = State.FINISHING
                            try { take!!.finish(::decoded) }
                            catch (failure: Throwable) { finish(TakeOutcome.FAILED, failure = failure) }
                        }, { failure ->
                            if (interrupted) {
                                interruptionFailure = failure
                                state = State.FINISHING
                                try { take!!.finish(::decoded) }
                                catch (decodeFailure: Throwable) { finish(TakeOutcome.FAILED, failure = decodeFailure) }
                            } else finish(TakeOutcome.FAILED, failure = failure)
                        })
                    }
                }
            }
        } catch (failure: Throwable) {
            cancelCapture()
            finish(TakeOutcome.FAILED, failure = failure)
        }
    }

    fun excludeFromHistory() {
        if (!retentionEligible || state == State.ENDED) return
        retentionEligible = false
        output.excludeHistory()
    }

    var paused = false
        private set

    fun pause(): Boolean {
        if (state != State.RECORDING || interrupted || paused) return false
        if (runCatching { capture.pause() }.isFailure) return false
        paused = true
        return true
    }

    fun resume(): Boolean {
        if (!paused) return false
        if (state != State.RECORDING || interrupted) { paused = false; return false }
        if (runCatching { capture.resume() }.isFailure) return false
        paused = false
        return true
    }

    fun holdDelivery(reason: DeliveryHold): Boolean {
        if ((dispatching && output.commitAttempted()) || interrupted || state !in setOf(State.DRAINING, State.FINISHING, State.COMPLETING)) return false
        deliveryHolds += reason
        return true
    }

    fun releaseDelivery(reason: DeliveryHold) {
        if (!deliveryHolds.remove(reason) || deliveryHeld) return
        pendingDelivery?.also { pendingDelivery = null; complete(it) }
    }

    private fun releaseAllDelivery() {
        deliveryHolds.clear()
        pendingDelivery?.also { pendingDelivery = null; complete(it) }
    }

    fun interrupt(onCaptureReleased: () -> Unit = {}) {
        if (state == State.NEW || state == State.ENDED || interrupted) return
        synchronized(audioLock) { interrupted = true }
        if (captureReleased) onCaptureReleased() else releaseNotice = onCaptureReleased
        if (dispatching) { invalidatedDuringDispatch = true; return }
        releaseAllDelivery()
        if (state == State.RECORDING) stop()
    }

    fun cancel(inputChanged: Boolean = false, onDiscarded: (Boolean) -> Unit = {}) {
        if (state == State.ENDED) return
        if (dispatching) {
            invalidatedDuringDispatch = true
            if (!inputChanged) { deliberatelyCancelledDuringDispatch = true; deferredDiscard = onDiscarded }
            return
        }
        cancelling = true
        var cancellationApplied = false
        var immediateDeletion: Boolean? = null
        if (inputChanged) {
            if (staged) output.receipt(HistoryDelivery.NOT_ATTEMPTED)
        } else output.discardStaged { deleted ->
            if (cancellationApplied) onDiscarded(deleted) else immediateDeletion = deleted
        }
        take?.cancel()
        cancelCapture()
        finish(if (inputChanged) TakeOutcome.INPUT_CHANGED else TakeOutcome.CANCELLED)
        cancellationApplied = true
        immediateDeletion?.let(onDiscarded)
    }

    private fun decoded(result: Result<String>) {
        if (state != State.FINISHING) return
        mark(TracePhase.FINAL_READY)
        val text = result.getOrElse { finish(TakeOutcome.FAILED, failure = it); return }
        state = State.COMPLETING
        if (interrupted) { saveInterrupted(text); return }
        if (text.isEmpty()) { complete(text); return }
        staged = true
        output.stage(text, retentionEligible, synchronized(audioLock) { capturedSamples }) { saved ->
            historySaved = saved
            if (state == State.COMPLETING && !cancelling) complete(text)
        }
    }

    private fun saveInterrupted(text: String) {
        output.saveInterrupted(text, retentionEligible) { saved ->
            historySaved = saved
            if (state == State.COMPLETING && !cancelling) finish(
                if (interruptionFailure == null) TakeOutcome.INPUT_CHANGED else TakeOutcome.FAILED,
                text, failure = interruptionFailure)
        }
    }

    private fun complete(text: String) {
        if (deliveryHeld && !interrupted) { pendingDelivery = text; return }
        if (interrupted) { saveInterrupted(text); return }
        var accepted: Boolean? = null
        try {
            dispatching = true
            accepted = try { if (text.isEmpty()) null else output.commit(text) { !deliveryHeld && !invalidatedDuringDispatch && state == State.COMPLETING } }
                finally { dispatching = false }
            if (deliberatelyCancelledDuringDispatch && accepted == false && !output.commitAttempted()) {
                output.discardStaged { deferredDiscard?.invoke(it); deferredDiscard = null }
                finish(TakeOutcome.CANCELLED)
                return
            }
            if (deliveryHeld && !interrupted && accepted == false && !output.commitAttempted()) { pendingDelivery = text; return }
            if (accepted != null) output.receipt(if (accepted) HistoryDelivery.ACCEPTED else
                if (output.commitAttempted()) HistoryDelivery.REJECTED else HistoryDelivery.NOT_ATTEMPTED)
            if (invalidatedDuringDispatch) {
                finish(if (accepted == true) TakeOutcome.COMPLETED else TakeOutcome.INPUT_CHANGED, text, accepted)
                return
            }
            if (state != State.COMPLETING) return
            if (accepted == false) {
                if (!output.commitAttempted()) {
                    finish(TakeOutcome.INPUT_CHANGED, text, null)
                    return
                }
                mark(TracePhase.COMMIT_REJECTED)
                finish(TakeOutcome.COMMIT_REJECTED, text, accepted)
                return
            }
            if (accepted == true) mark(TracePhase.COMMIT_ACCEPTED)
            dispatching = true
            val returned = try { output.returnToKeyboard() } finally { dispatching = false }
            if (invalidatedDuringDispatch) {
                finish(TakeOutcome.COMPLETED, text, accepted, returned)
                return
            }
            if (state != State.COMPLETING) return
            mark(TracePhase.RETURN_REQUESTED)
            finish(TakeOutcome.COMPLETED, text, accepted, returned)
        } catch (failure: Throwable) {
            if (text.isNotEmpty() && accepted == null && deliberatelyCancelledDuringDispatch && !output.commitAttempted()) {
                output.discardStaged { deferredDiscard?.invoke(it); deferredDiscard = null }
                finish(TakeOutcome.CANCELLED)
                return
            }
            finish(TakeOutcome.FAILED, text, committed = accepted, failure = failure)
        }
    }

    private fun finish(
        outcome: TakeOutcome, text: String? = null, committed: Boolean? = null,
        returned: Boolean? = null, failure: Throwable? = null,
    ) {
        if (state == State.ENDED) return
        state = State.ENDED
        take?.cancel()
        terminal = TakeResult(outcome, text, emptyMap(), committed, returned, failure, retentionEligible, interrupted, historySaved && retentionEligible)
        cleanup()
    }

    private fun heard(): TakeAudio = synchronized(audioLock) {
        TakeAudio(capturedSamples, runCatching { take?.drainPauses() }.getOrNull().orEmpty(),
            decodedAtStop?.let { capturedSamples - it })
    }

    private fun cancelCapture() {
        if (captureReleased) return
        capture.cancelWithResult { result ->
            deliver.execute {
                if (result.isFailure) {
                    output.captureReleaseFailed()
                    return@execute
                }
                captureReleased = true
                releaseNotice?.also { releaseNotice = null; it() }
                cleanup()
            }
        }
    }

    fun retryCaptureRelease() { if (!captureReleased && state == State.ENDED) cancelCapture() }

    private fun cleanup() {
        if (state == State.ENDED && captureReleased && !cleaned) {
            cleaned = true
            mark(TracePhase.TAKE_ENDED)
            try {
                output.finished(requireNotNull(terminal).copy(eventsNs = synchronized(events) { events.toMap() }, audio = heard()), pcm)
            } finally {
                pcm.fill(0)
                pcm = ByteArray(0)
                releaseSegmenter()
            }
        }
    }
}