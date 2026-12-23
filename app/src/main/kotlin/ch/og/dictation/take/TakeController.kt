package ch.og.dictation.take

import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.collectedtake.CollectedTakes
import ch.og.dictation.collectedtake.CollectionCandidate
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.diagnostics.OpaqueId
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.diagnostics.TraceDetail
import ch.og.dictation.history.HistoryDelivery
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.HistoryTakeOutput
import ch.og.dictation.ime.EditorAccess
import ch.og.dictation.ime.InputSession
import ch.og.dictation.ime.Insertion
import ch.og.dictation.ime.commitToInput
import ch.og.dictation.panel.HeldPanel
import ch.og.dictation.panel.PanelChoice
import ch.og.dictation.panel.PanelPhase
import ch.og.dictation.panel.PanelState
import ch.og.dictation.panel.panelFrame
import ch.og.dictation.takerecord.TakeRecords
import ch.og.dictation.takerecord.TargetApp
import java.util.concurrent.atomic.AtomicBoolean

class TakeController(
    private val host: TakeHost,
    private val scheduler: TakeScheduler,
    private val opener: TakeOpener,
    private val editor: EditorPort,
    private val diagnostics: TakeDiagnostics,
    private val rotations: RotationCounter,
    private val microphone: TakeMicrophone,
    private val log: TakeLog,
) {
    companion object {
        const val CONFIRM_DELAY_MS = 100L
    }
    private var ringLive = false
    private var phase = PanelPhase.OPENING
    private var editorRetentionEligible = false
    private var takeRetentionEligible: Boolean? = null
    private var saveTake = false
    private val session = InputSession()
    private var returning = false
    private inner class Take(
        val number: Long,
        private val trace: TakeTrace,
    ) : TakeOutput {
        var takeSession: TakeSession? = null
        var recordingToken: Long? = null
        var authority: Long? = null
        var feedback: RecordingFeedback? = null
        val captureEnded = AtomicBoolean(false)
        var releaseRetry = false
        var history: HistoryTakeOutput? = null
        var pendingConfirm: PendingConfirm? = null
        var receipt: TakeReceipt = TakeReceipt.None
        var takeRecords: TakeRecords? = null
        var collectedTakes: CollectedTakes? = null
        var collection: CollectionCandidate? = null
        private var attempted = false
        var field: FieldIdentity? = null
        var connection: EditorConnection? = null
        var appPackage: String? = null
        var targetApp: TargetApp? = null
        var locked = false
        var heldForRotation = false
        var interrupted = false
        var stopPressed = false
        var atRest = false
        var stopWait = false
        var readBackWait = false

        val live: Boolean get() = this === latest

        fun end() {
            takeSession = null
            recordingToken = null
            authority = null
            releaseRetry = false
            history = null
            pendingConfirm = null
            startupTake = null
        }

        private inline fun <T> ifLive(stale: T, action: () -> T): T = if (live) action() else stale

        override fun captureReleaseFailed() = ifLive(Unit) {
            releaseRetry = true
            showPhase(PanelPhase.RELEASE_FAILED)
        }
        override fun commit(text: String) = commitForSession(this, ifLive(null) { authority }, text) { attempted = true }
        override fun commit(text: String, allowed: () -> Boolean) =
            commitForSession(this, ifLive(null) { authority }, text, allowed) { attempted = true }
        override fun commitAttempted() = attempted
        override fun returnToKeyboard(): Boolean {
            if (!session.matches(ifLive(null) { authority })) return false
            returning = true
            return try { host.returnToKeyboard() }
            finally { scheduler.post { returning = false } }
        }
        override fun finished(result: TakeResult, pcm: ByteArray) {
            val lateLook = pendingConfirm != null && !result.interrupted && result.outcome == TakeOutcome.COMMIT_REJECTED
            if (!lateLook) diagnostics.terminal(result.outcome, number)
            trace.finished(result, receipt)
            val collected = collectedTakes
            if (trace.collectsTake && collected != null) collection = CollectionCandidate(pcm.copyOf(),
                result.text.orEmpty(), result.retentionEligible, result.interrupted, collected)
            if (!(lateLook && live)) writeTakeRecord(this, result, inserted = result.commitAccepted == true)
            ifLive(Unit) { takeFinished(this, result); return }
            outcomeIn(this)
        }
    }
    private var latest: Take? = null
    private var microphoneBusy = false
    private var autoStartLatched = false
    private var destroyed = false
    val microphoneOwnerListener: (MicrophoneState) -> Unit = {
        scheduler.post { if (!destroyed) updateSharedMicrophone() }
    }
    private var inputViewVisible = false
    private var editorRetention = EditorRetention.NO_EDITOR
    private var editorIdentity: FieldIdentity? = null
    private var outcomePending: Take? = null
    private var held: HeldText? = null
    private var editorPackage: String? = null
    private var inputStarted = false
    private var choice: PanelChoice? = null
    private val rotationHold: RotationHold = RotationHold(scheduler, rotations,
        gapExpired = {
            if (rotationHold.inEpisode) {
                if (rotationHold.holding) { log.record(LogEvent.ROTATION_HOLD_PANEL_DID_NOT_RETURN); rotationEvent(RotationEvent.HOLD_GAP_EXPIRED); interruptTake() }
                else rotationSettled()
            }
        },
        panelSettled = { if (!rotationHold.holding && inputViewVisible && session.matches(latest?.recordingToken)) rotationSettled() },
        panelRequest = { if (rotationHold.holding && inputStarted && !inputViewVisible && !destroyed) host.requestPanel() })

    val takeActive: Boolean get() = latest?.takeSession?.active == true

    var startupTake: OpaqueId? = null
        private set

    private val interrupted: Boolean get() = latest?.interrupted == true

    private val awaitingOutcome: Boolean
        get() = latest?.let { outcomePending === it && !takeActive && (it.interrupted || it.readBackWait) } == true

    private val stopWait: Boolean get() = latest?.stopWait == true

    fun recordingConfigChanged(silenced: () -> Boolean) {
        if (rotationHold.holding && !stopWait && silenced()) silencedDuringHold()
    }

    fun screenOff() {
        outcomePending?.locked = true
        if (held != null) { clearHeld(); showIdle() }
        editorEvent(EditorEvent.SCREEN_OFF)
    }

    fun panelCreated() {
        held?.warn(false)
    }

    fun microphonePressed() {
        if (microphone.state().releaseFailed) {
            latest?.releaseRetry = false
            showPhase(PanelPhase.STOPPING)
            microphone.retryRelease()
        } else if (takeActive) stopAndInsert() else startRecording()
    }

    fun inputStart(retention: EditorRetention, packageName: String?, identity: FieldIdentity?) {
        editorRetention = retention
        editorRetentionEligible = editorRetention.eligible
        editorPackage = packageName
        editorIdentity = identity
        inputStarted = true
        held?.warn(false)
        if (held != null && editorPackage != held?.from) { clearHeld(); showIdle() }
        followCollectionSetting()
        render()
        session.start()
        editorEvent(EditorEvent.INPUT_START)
    }

    fun inputViewStart() {
        inputViewVisible = true
        session.resume()
        editorEvent(EditorEvent.INPUT_VIEW_START)
        if (returning || takeActive) return
        if (microphone.state().occupied) {
            noteMicrophoneBusy()
            updateSharedMicrophone()
            return
        }
        if (held != null) {
            showIdle()
            return
        }
        if (microphone.state().explicitStartRequired) {
            autoStartLatched = true
            showIdle()
            return
        }
        if (autoStartLatched) {
            followCollectionSetting()
            render()
            return
        }
        takeRetentionEligible = null
        startupTake = diagnostics.takeOpening()
        diagnostics.observeGeometry(startupTake)
        showIdle()
        if (host.hasMicPermission()) startRecording() else requestMicPermission()
    }

    fun inputViewHidden() {
        inputViewVisible = false
        setRingLive(false)
        session.invalidate()
    }

    fun inputFinish() {
        inputStarted = false
        session.invalidate()
        editorEvent(EditorEvent.INPUT_FINISH)
    }

    fun windowHidden() {
        session.invalidate()
        editorEvent(EditorEvent.WINDOW_HIDDEN)
    }

    fun editorEvent(event: EditorEvent): EditorDecision {
        rotations.observe()
        val decision = EditorEventPolicy.decide(event, TakeFacts(
            active = takeActive, returning = returning, sameSession = session.matches(latest?.recordingToken),
            capturing = takeActive && !stopWait && !interrupted,
            finishing = takeActive && stopWait && !interrupted,
            rotation = rotationHold.identified(event), otherApp = anotherApp()))
        if (event == EditorEvent.INPUT_START && takeActive && decision == EditorDecision.REVOKE_AUTHORITY) judgeField()
        when (decision) {
            EditorDecision.NOTHING -> if (event == EditorEvent.INPUT_VIEW_START && takeActive && !returning) panelVisible()
            EditorDecision.REVOKE_AUTHORITY -> {
                rotationHold.authorityRevoked(granted = latest?.authority != null)
                revokeAuthority()
                if (event == EditorEvent.INPUT_START && editorRetention.positivelyPrivate) excludeFromHistoryAndHidePrivateApp()
                enterRotationHold(event)
            }
            EditorDecision.INTERRUPT -> interruptTake()
        }
        return decision
    }

    private fun judgeField() {
        val now = editorIdentity
        val same = now?.isSameFieldAs(latest?.field) == true
        rotationEvent(RotationEvent.FIELD_JUDGED, same, detail = TraceDetail.FieldJudged(
            sameField = same, typeNull = now?.typeNull ?: true, selValid = now?.selValid ?: false,
            connectionChanged = editor.live() != latest?.connection))
        when (rotationHold.judge(same, stopWait)) {
            RotationHold.Judgement.WITHHELD -> log.record(LogEvent.AUTHORITY_WITHHELD)
            RotationHold.Judgement.RETURNED -> log.record(LogEvent.AUTHORITY_RETURNED)
            RotationHold.Judgement.UNCHANGED -> Unit
        }
    }

    private fun anotherApp(): Boolean {
        val mine = latest?.appPackage
        val current = editorPackage
        return mine != null && current != null && current != mine
    }

    private fun enterRotationHold(event: EditorEvent) {
        val entered = rotationHold.enter()
        latest?.heldForRotation = true
        if (entered) {
            rotationEvent(RotationEvent.HOLD_ENTERED)
            log.record(LogEvent.ROTATION_HOLD_ENTERED)
            setRingLive(false)
        }
        if (stopWait) latest?.takeSession?.holdDelivery(DeliveryHold.ROTATION)
        rotationHold.startGapOnce()
        if (stopWait) { requestOwnPanelForNewEditor(event); return }
        val silenced = host.captureSilenced()
        if (silenced) { silencedDuringHold(); return }
        requestOwnPanelForNewEditor(event)
    }

    private fun requestOwnPanelForNewEditor(event: EditorEvent) {
        if (event != EditorEvent.INPUT_START && event != EditorEvent.INPUT_VIEW_FINISH && event != EditorEvent.WINDOW_HIDDEN) return
        rotationHold.askForPanel()
    }

    private fun restoreAfterRotation() {
        if (!takeActive || interrupted) return
        latest?.takeSession?.releaseDelivery(DeliveryHold.ROTATION)
    }

    private fun silencedDuringHold() {
        log.record(LogEvent.ROTATION_HOLD_CAPTURE_SILENCED)
        rotationEvent(RotationEvent.HOLD_SILENCED)
        interruptTake()
    }

    private fun rotationSettled() {
        if (rotationHold.inEpisode) rotationEvent(RotationEvent.HOLD_SETTLED)
        rotationHold.settle()
        if (takeActive && !interrupted && editorRetention.excludesSettledTake) excludeFromHistoryAndHidePrivateApp()
        restoreAfterRotation()
    }

    private fun endHoldAndForgetRotation() {
        rotationHold.forget()
        render()
    }

    private fun panelVisible() {
        val record = latest ?: return
        record.recordingToken = session.token()
        if (rotationHold.authorityReturnsWithPanel && stopWait && !interrupted) record.authority = record.recordingToken
        if (editorRetention.positivelyPrivate) excludeFromHistoryAndHidePrivateApp()
        if (rotationHold.panelReturned() && !interrupted && !stopWait && choice == null) setRingLive(true)
        settleAfterRotation()
    }

    private fun excludeFromHistoryAndHidePrivateApp() {
        if (EditorRetentionPolicy.asksNotToBeLearned(editorRetention)) latest?.targetApp = TargetApp.PRIVATE
        if (takeRetentionEligible != true) return
        takeRetentionEligible = false
        latest?.takeSession?.excludeFromHistory()
        render()
    }

    fun settleAfterRotation() {
        if (!takeActive || rotationHold.holding || !inputViewVisible || !rotationHold.identified()) return
        rotationHold.awaitSettle()
    }

    private fun revokeAuthority() {
        latest?.authority = null
    }

    fun rotationEvent(event: RotationEvent, flag: Boolean? = null, configDiff: Int? = null, handledConfig: Int? = null,
                      retention: EditorRetention? = null, detail: TraceDetail? = null) {
        if (!diagnostics.tracing) return
        diagnostics.event(event, traceFacts(), flag, configDiff, handledConfig, retention, detail)
    }

    private fun traceFacts(): TakeTraceFacts {
        val rotation = rotations.observe()
        val token = latest?.recordingToken
        return TakeTraceFacts(active = takeActive, liveSession = token != null && session.matches(token),
            view = rotations.view, take = latest?.number, rotation = rotation, rotations = rotations.changes)
    }

    fun beginDestroy() {
        destroyed = true
        outcomePending = null
        rotationHold.end()
    }

    fun finishDestroy() {
        session.invalidate()
        if (takeActive) interruptTake()
        if (latest?.releaseRetry == true) microphone.retryRelease()
        latest?.feedback?.stop()
    }

    private fun startRecording() {
        if (takeActive || held != null || outcomePending != null) return
        if (microphone.state().occupied) {
            noteMicrophoneBusy()
            updateSharedMicrophone()
            return
        }
        microphone.acceptExplicitStart()
        microphoneBusy = false
        autoStartLatched = false
        choice = null
        render()
        if (!host.hasMicPermission()) {
            showPhase(PanelPhase.NO_PERMISSION)
            return
        }
        val previous = latest
        val number = (previous?.number ?: 0L) + 1
        if (startupTake == null) startupTake = diagnostics.takeOpening()
        val trace = diagnostics.takeStarting(number, startupTake, editorRetentionEligible)
        saveTake = trace.collectsTake
        render()
        val record = Take(number, trace)
        latest = record
        rotationEvent(RotationEvent.CAPTURE_START)
        var started = false
        try {
            outcomePending = record
            record.recordingToken = session.token()
            record.field = host.currentField()
            record.connection = editor.live()
            record.appPackage = editorPackage
            record.targetApp = if (EditorRetentionPolicy.asksNotToBeLearned(editorRetention)) TargetApp.PRIVATE else record.field?.targetApp()
            val retentionEligible = editorRetentionEligible
            takeRetentionEligible = retentionEligible
            render()
            showPhase(PanelPhase.OPENING)
            rotations.observe()
            rotationHold.takeStarted()
            render()
            val currentFeedback = RecordingFeedback()
            previous?.feedback?.stop()
            record.feedback = currentFeedback
            setRingLive(true)
            val opened = opener.open(TakeStart(record, trace, currentFeedback, onStarted = {
                trace.captureStarted()
                scheduler.post {
                    if (liveOnPanel(record) && takeActive && !record.stopWait && !record.interrupted) {
                        showPhase(PanelPhase.RECORDING)
                    }
                }
            }, onInterrupted = {
                record.captureEnded.set(true)
                trace.event(RotationEvent.CAPTURE_INTERRUPTED)
                scheduler.post {
                    if (liveOnPanel(record) && takeActive) {
                        interruptTake()
                    }
                }
            }, executor = scheduler.executor, retentionEligible = retentionEligible, notice = { recordHistoryNotice(it) }))
            record.history = opened.history
            record.receipt = opened.receipt
            record.takeRecords = opened.records
            record.collectedTakes = opened.collected
            record.takeSession = opened.session
            started = true
            render()
            log.record(LogEvent.RECORDING_STARTED)
        } catch (e: Exception) {
            rotationEvent(RotationEvent.CAPTURE_FAILED)
            rotationEvent(RotationEvent.CAPTURE_NOT_ACQUIRED)
            rotationEvent(RotationEvent.TERMINAL_FAILED)
            diagnostics.startFailed(startupTake)
            if (!started) outcomePending = null
            startupTake = null
            record.feedback?.stop()
            showIdle()
            log.record(LogEvent.TAKE_START_FAILED, e)
            showPhase(PanelPhase.FAILED)
            if (microphone.state().occupied) updateSharedMicrophone()
        }
    }

    private fun writeTakeRecord(take: Take, result: TakeResult, inserted: Boolean) {
        val record = takeRecordOf(result, take.stopPressed, inserted, take.targetApp, take.receipt.configuration)
        val collection = take.collection.also { take.collection = null }
        take.takeRecords?.keep(record, collection?.keeperFor(record))
    }

    private fun takeFinished(record: Take, result: TakeResult) {
        val pending = record.pendingConfirm
        val history = record.history
        record.end()
        endHoldAndForgetRotation()
        if (result.interrupted) {
            choice = null
            val keep = textToHold(record, result)
            if (keep != null) hold(record, keep, result.historySaved)
            outcomeIn(record)
            followCollectionSetting()
            showPhase(PanelPhase.NOT_INSERTED)
            return
        }
        choice = null
        showIdle(ended = record)
        if (pending != null && result.outcome == TakeOutcome.COMMIT_REJECTED) {
            confirmLater(pending, result, record, history)
            return
        }
        val keep = textToHold(record, result)
        if (keep != null) {
            hold(record, keep, result.historySaved)
            showPhase(PanelPhase.NOT_INSERTED)
        } else if (notInsertedText(result) != null) {
            showPhase(PanelPhase.NOT_INSERTED)
        } else if (result.outcome == TakeOutcome.FAILED || result.outcome == TakeOutcome.COMMIT_REJECTED) {
            log.record(if (result.outcome == TakeOutcome.FAILED) LogEvent.TAKE_FAILED else LogEvent.TAKE_COMMIT_REJECTED,
                result.failure)
            showPhase(PanelPhase.FAILED)
        }
        if (microphone.state().occupied) updateSharedMicrophone()
    }

    private fun stopAndInsert() {
        if (!takeActive || stopWait || interrupted) return
        val record = latest ?: return
        if (editorRetention.excludesSettledTake) excludeFromHistoryAndHidePrivateApp()
        val granted = rotationHold.stopGrantsAuthority()
        record.authority = record.recordingToken?.takeIf { granted && session.matches(it) }
        record.stopWait = true
        record.stopPressed = true
        render()
        record.feedback?.stop()
        setRingLive(false)
        showPhase(PanelPhase.FINISHING)
        record.takeSession?.stop()
    }

    private fun commitForSession(record: Take, token: Long?, text: String, allowed: () -> Boolean = { true }, onAttempt: () -> Unit): Boolean {
        scheduler.checkThread()
        rotationEvent(RotationEvent.COMMIT_ATTEMPT)
        val result = commitToInput(Insertion(session, token, text, allowed, requireLive = record.heldForRotation),
            EditorAccess(editor.live(), { editor.live() }, { it.textBeforeCursor(1) },
                { connection, content -> onAttempt(); writeAndVerify(record, connection, content, token) }, refused = {
                    onAttempt()
                    log.record(LogEvent.COMMIT_REFUSED_INACTIVE)
                    rotationEvent(RotationEvent.COMMIT_REFUSED_INACTIVE)
                }))
        if (result == null) return false
        return result.also {
            rotationEvent(if (it) RotationEvent.COMMIT_ACCEPTED else RotationEvent.COMMIT_REJECTED)
        }
    }

    private class PendingConfirm(val connection: EditorConnection, val content: String, val extractedBefore: Int?, val token: Long?)

    private fun writeAndVerify(record: Take, connection: EditorConnection, content: String, token: Long?): Boolean {
        if (!record.heldForRotation) return connection.write(content)
        val extractedBefore = InsertReadBack.extractedLength(connection)
        if (!connection.write(content)) return false
        val check = InsertReadBack.look(connection, content, extractedBefore)
        if (check != InsertCheck.NONE) { traceVerified(true, check); return true }
        record.pendingConfirm = PendingConfirm(connection, content, extractedBefore, token)
        return false
    }

    private fun traceVerified(verified: Boolean, check: InsertCheck) =
        rotationEvent(RotationEvent.COMMIT_VERIFIED, verified, detail = TraceDetail.CommitVerified(verified, check.ordinal))

    private fun confirmLater(pending: PendingConfirm, result: TakeResult, take: Take, history: HistoryTakeOutput?) {
        take.readBackWait = true
        outcomePending = take
        render()
        scheduler.postDelayed(CONFIRM_DELAY_MS, Runnable {
            take.readBackWait = false
            if (outcomePending === take) { outcomeIn(take); render() }
            if (destroyed) {
                writeTakeRecord(take, result, inserted = false)
                diagnostics.takeEvent(RotationEvent.TERMINAL_COMMIT_REJECTED, take.number)
                return@Runnable
            }
            val live = editor.live() == pending.connection && session.matches(pending.token)
            val check = if (live) InsertReadBack.look(pending.connection, pending.content, pending.extractedBefore) else InsertCheck.NONE
            traceVerified(check != InsertCheck.NONE, check)
            writeTakeRecord(take, result, inserted = check != InsertCheck.NONE)
            if (check != InsertCheck.NONE) {
                history?.receipt(HistoryDelivery.ACCEPTED)
                diagnostics.takeEvent(RotationEvent.TERMINAL_COMPLETED, take.number)
                if (held == null) host.returnToKeyboard()
                return@Runnable
            }
            diagnostics.takeEvent(RotationEvent.TERMINAL_COMMIT_REJECTED, take.number)
            val keep = textToHold(take, result)
            if (keep != null) hold(take, keep, result.historySaved, unconfirmed = true)
            showPhase(PanelPhase.NOT_INSERTED)
        })
    }

    private fun interruptTake() {
        val record = latest ?: return
        val old = record.takeSession ?: return
        endHoldAndForgetRotation()
        microphone.requireExplicitStart()
        revokeAuthority()
        choice = null
        if (record.interrupted) { render(); return }
        record.interrupted = true
        autoStartLatched = true
        session.invalidate()
        record.feedback?.stop()
        setRingLive(false)
        showPhase(PanelPhase.STOPPING)
        old.interrupt {
            if (record.live) {
                record.end()
                followCollectionSetting()
                showPhase(PanelPhase.NOT_INSERTED)
            }
        }
    }

    private fun outcomeIn(record: Take) {
        if (outcomePending === record) outcomePending = null
    }

    fun backKey(): Boolean {
        if (held != null) { cancelAndReturn(); return true }
        if (!takeActive) return false
        if (choice != null) chooseSafe() else openChoice()
        return true
    }

    private fun openChoice() {
        if (stopWait) openFinishingChoice() else openRecordingChoice()
    }

    private fun openRecordingChoice() {
        if (choice != null || !takeActive || stopWait || interrupted) return
        if (!pauseForChoice()) { interruptTake(); return }
        setRingLive(false)
        showPhase(choicePhase(PanelChoice.RECORDING))
    }

    private fun pauseForChoice(): Boolean {
        if (latest?.captureEnded?.get() == true || latest?.takeSession?.pause() != true) return false
        diagnostics.takeEvent(RotationEvent.CAPTURE_PAUSED, latest?.number ?: 0L)
        choice = PanelChoice.RECORDING
        return true
    }

    private fun openFinishingChoice() {
        if (choice != null || !takeActive || !stopWait || interrupted) return
        if (!holdForChoice()) return
        showPhase(choicePhase(PanelChoice.FINISHING))
    }

    private fun holdForChoice(): Boolean {
        if (latest?.takeSession?.holdDelivery(DeliveryHold.FINISHING_CHOICE) != true) return false
        choice = PanelChoice.FINISHING
        return true
    }

    private fun choicePhase(open: PanelChoice): PanelPhase = when (open) {
        PanelChoice.RECORDING -> PanelPhase.PAUSED
        PanelChoice.FINISHING -> PanelPhase.FINISHING_CHOICE
    }

    private fun continuedPhase(closed: PanelChoice): PanelPhase = when (closed) {
        PanelChoice.RECORDING -> PanelPhase.RECORDING
        PanelChoice.FINISHING -> PanelPhase.FINISHING
    }

    private fun chooseSafe() {
        when (val open = choice) {
            PanelChoice.RECORDING -> {
                if (!resumeFromChoice()) { render(); interruptTake(); return }
                showPhase(continuedPhase(open))
                if (!rotationHold.holding) setRingLive(true)
            }
            PanelChoice.FINISHING -> {
                choice = null
                showPhase(continuedPhase(open))
                latest?.takeSession?.releaseDelivery(DeliveryHold.FINISHING_CHOICE)
            }
            null -> Unit
        }
    }

    private fun resumeFromChoice(): Boolean {
        choice = null
        if (latest?.takeSession?.resume() != true) return false
        diagnostics.takeEvent(RotationEvent.CAPTURE_RESUMED, latest?.number ?: 0L)
        return true
    }

    fun chooseStop() {
        if (choice != PanelChoice.RECORDING) return
        choice = null
        latest?.stopPressed = true
        render()
        if (latest?.captureEnded?.get() == true) interruptTake() else stopAndInsert()
    }

    private fun chooseDiscard() {
        if (choice == null) return
        val record = latest ?: return
        val current = record.takeSession ?: return
        rotationEvent(RotationEvent.CANCEL_REQUESTED)
        choice = null
        record.authority = null
        microphone.requireExplicitStart()
        current.cancel()
        log.record(LogEvent.TAKE_CANCELLED_BY_USER)
        record.stopWait = false
        showIdle()
    }

    private fun panelState() = PanelState(
        phase = phase,
        choice = choice,
        running = takeActive && !interrupted,
        finishing = stopWait,
        held = held?.panel,
        awaitingOutcome = awaitingOutcome,
        privateField = takeRetentionEligible == false,
        banner = saveTake,
        ringLive = ringLive,
    )

    fun render() {
        host.show(panelFrame(panelState()), latest?.feedback)
    }

    private fun setRingLive(live: Boolean) {
        ringLive = live
        render()
    }

    fun cancelAndReturn() {
        if (held != null) {
            val state = held
            if (state != null && !state.panel.warned) { state.warn(true); render(); return }
            val token = session.token()
            clearHeld()
            microphone.acceptExplicitStart()
            showIdle()
            if (token != null && session.matches(token)) host.returnToKeyboard()
            return
        }
        if (choice != null) { chooseSafe(); return }
        if (takeActive && !interrupted) { openChoice(); return }
        render()
        if (takeActive) { host.returnToKeyboard(); return }
        val token = latest?.recordingToken ?: session.token()
        showIdle()
        if (session.matches(token)) host.returnToKeyboard()
    }

    private class HeldText(val text: String, val from: String?, var panel: HeldPanel) {
        fun warn(on: Boolean) { panel = panel.copy(warned = on) }
    }

    private fun notInsertedText(result: TakeResult): String? = when (result.outcome) {
        TakeOutcome.COMMIT_REJECTED, TakeOutcome.INPUT_CHANGED -> result.text
        TakeOutcome.FAILED -> result.text.takeIf { result.commitAccepted != true }
        TakeOutcome.COMPLETED, TakeOutcome.CANCELLED -> null
    }?.takeIf { it.isNotBlank() }

    private fun textToHold(record: Take, result: TakeResult): String? =
        notInsertedText(result)?.takeIf { !record.locked && editorPackage == record.appPackage }

    private fun hold(record: Take, text: String, historyKeepsIt: Boolean, unconfirmed: Boolean = false) {
        held = HeldText(text, record.appPackage, HeldPanel(inHistory = historyKeepsIt, unconfirmed = unconfirmed))
    }

    private fun clearHeld() { held = null }

    fun onSafeAction() { if (held != null) copyHeld() else chooseSafe() }

    fun onDiscardAction() { if (held != null) discardHeld() else chooseDiscard() }

    private fun copyHeld() {
        val state = held ?: return
        host.copy(state.text)
        clearHeld()
        microphone.acceptExplicitStart()
        showIdle()
        host.returnToKeyboard()
    }

    private fun discardHeld() {
        clearHeld()
        microphone.acceptExplicitStart()
        log.record(LogEvent.HELD_TEXT_DISCARDED)
        showIdle()
    }

    private fun followCollectionSetting() {
        if (!takeActive) saveTake = diagnostics.collectsNextTake(editorRetentionEligible)
    }

    private fun showIdle(ended: Take? = null) {
        endLiveParts()
        followCollectionSetting()
        render()
        if (ended != null) outcomeIn(ended)
        val rest = restPhase()
        if (rest == null) updateSharedMicrophone() else showPhase(rest)
        render()
    }

    private fun endLiveParts() {
        latest?.atRest = true
        latest?.feedback?.stop()
        latest?.feedback = null
        ringLive = false
        if (!takeActive) latest?.releaseRetry = false
    }

    private fun restPhase(): PanelPhase? = when {
        latest?.releaseRetry == true && takeActive -> PanelPhase.RELEASE_FAILED
        takeActive || outcomePending != null -> PanelPhase.STOPPING
        microphone.state().occupied -> null
        else -> PanelPhase.IDLE
    }

    private fun updateSharedMicrophone() {
        val owner = microphone.state()
        if (takeActive) return
        if (owner.occupied) {
            noteMicrophoneBusy()
            showPhase(busyPhase(owner))
        } else if (microphoneBusy) showIdle()
    }

    private fun noteMicrophoneBusy() {
        microphoneBusy = true
        autoStartLatched = true
    }

    private fun busyPhase(owner: MicrophoneState): PanelPhase =
        if (owner.releaseFailed) PanelPhase.RELEASE_FAILED else PanelPhase.STOPPING

    private fun liveOnPanel(record: Take) = record.live && !record.atRest

    private fun recordHistoryNotice(notice: HistoryNotice) {
        host.historyNotice(notice)
    }

    private fun showPhase(next: PanelPhase) {
        phase = next
        render()
    }

    private var permissionAsked = false

    private fun requestMicPermission() {
        showPhase(PanelPhase.NO_PERMISSION)
        if (permissionAsked) return
        permissionAsked = true
        host.askPermission()
    }
}
