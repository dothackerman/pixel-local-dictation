package ch.og.dictation.take

import ch.og.dictation.R
import ch.og.dictation.openTake
import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.Recorder
import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.diagnostics.RotationTrace
import ch.og.dictation.diagnostics.StartupTrace
import ch.og.dictation.diagnostics.TraceDiagnostics
import ch.og.dictation.history.HistoryCompletion
import ch.og.dictation.history.HistoryDelivery
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.HistoryStore
import ch.og.dictation.panel.PanelChoice
import ch.og.dictation.panel.PanelFrame
import ch.og.dictation.recognition.Engine
import java.io.File
import java.nio.file.Files
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

class TakeControllerTest {
    private val effects = mutableListOf<String>()

    private inner class Host : TakeHost {
        val frames = mutableListOf<PanelFrame>()
        val copied = mutableListOf<String>()
        val notices = mutableListOf<HistoryNotice>()
        var returns = 0
        var panelRequests = 0
        var asked = 0
        var permission = true
        var duringReturn: () -> Unit = {}
        override fun show(frame: PanelFrame, feedback: RecordingFeedback?) {
            if (frames.lastOrNull()?.status != frame.status) effects += "status:" + STATUS.getValue(frame.status)
            frames += frame
        }
        override fun returnToKeyboard(): Boolean { returns++; effects += "return"; duringReturn(); return true }
        override fun requestPanel() { panelRequests++; effects += "request_panel" }
        override fun copy(text: String) { copied += text; effects += "copy:$text" }
        override fun askPermission() { asked++ }
        override fun historyNotice(notice: HistoryNotice) { notices += notice }
        override fun hasMicPermission() = permission
        var silenced = false
        override fun captureSilenced() = silenced
        override fun currentField(): FieldIdentity? = FIELD
    }

    private class Scheduler : TakeScheduler {
        private class Entry(val at: Long, val order: Long, val action: Runnable)
        private val thread = Thread.currentThread()
        private val queue = mutableListOf<Entry>()
        private var now = 0L
        private var posted = 0L
        var wrongThread = false
        @Volatile var holdForeignPosts = false
        val heldPosts = LinkedBlockingQueue<Runnable>()
        private fun add(delayMs: Long, action: Runnable) {
            if (holdForeignPosts && Thread.currentThread() !== thread) { heldPosts.add(action); return }
            synchronized(queue) { queue += Entry(now + delayMs, posted++, action) }
        }
        private fun next(until: Long): Entry? = synchronized(queue) {
            queue.filter { it.at <= until }.minWithOrNull(compareBy({ it.at }, { it.order }))?.also { queue.remove(it); now = maxOf(now, it.at) }
        }
        override fun post(action: Runnable) = add(0, action)
        override fun postDelayed(delayMs: Long, action: Runnable): TakeScheduler.Cancellable {
            add(delayMs, action)
            return TakeScheduler.Cancellable { synchronized(queue) { queue.removeAll { it.action === action } } }
        }
        override val executor = Executor { add(0, it) }
        override fun checkThread(what: String) { check(!wrongThread && Thread.currentThread() === thread) { "$what off the take's thread" } }
        fun drain() { while (true) (next(synchronized(queue) { now }) ?: return).action.run() }
        fun advance(ms: Long) {
            val end = synchronized(queue) { now } + ms
            while (true) (next(end) ?: break).action.run()
            synchronized(queue) { now = end }
        }
    }

    private inner class Field : EditorConnection {
        val written = mutableListOf<String>()
        var shows = true
        var reads = 0
        var duringRead: () -> Unit = {}
        var duringWrite: () -> Unit = {}
        var accepts = true
        var writeThrows = false
        var dead = false
        private val content = StringBuilder()
        override fun write(text: String): Boolean {
            written += text; effects += "write:$text"
            if (writeThrows) error("synthetic editor failure")
            if (!accepts) return false
            if (!dead) content.append(text)
            duringWrite()
            return true
        }
        override fun textBeforeCursor(chars: Int): CharSequence? {
            reads++; duringRead()
            return if (dead) null else if (shows) content.takeLast(chars) else ""
        }
        override fun extractedLength(): Int? = null
    }

    private class Rotations : RotationCounter {
        var observed = 0
        override fun observe(): Int { observed++; return 0 }
        override var changes = 0L
        override val view: Long? = null
    }

    private var recordings = false
    private var recordingSaves = 0
    private var startupTrace = false
    private var startupTakes = 0
    private val geometryTakes = mutableListOf<String?>()
    private val lab = object : TraceDiagnostics.Lab {
        override val startup: StartupTrace? = null
        override fun beginStartupTake(): String? = if (startupTrace) "startup-${++startupTakes}" else null
        override fun observeGeometry(take: String?) { geometryTakes += take }
        override fun recordingEnabled() = recordings
        override fun saveRecording(pcm: ByteArray, result: TakeResult) { recordingSaves++ }
    }

    private val log = object : TakeLog {
        override fun info(message: String) {}
        override fun warn(message: String) {}
        override fun error(message: String) {}
    }

    private val folder: File = Files.createTempDirectory("take-controller").toFile()
    private val host = Host()
    private val scheduler = Scheduler()
    private val input = FakeMicrophone()
    private val field = Field()
    private var live: EditorConnection? = field
    private val rotations = Rotations()
    private val diagnostics = TraceDiagnostics(lab)
    private val flushes = AtomicInteger()
    @Volatile private var holdDecode = false
    private val heldDecodes = LinkedBlockingQueue<Runnable>()
    private fun runHeldDecodes() { holdDecode = false; while (true) (heldDecodes.poll() ?: return).run() }
    @Volatile private var holdHistory = false
    private val heldHistory = LinkedBlockingQueue<Runnable>()
    private fun runHeldHistory() { holdHistory = false; while (true) (heldHistory.poll() ?: return).run() }
    @Volatile private var decodeFails = false
    private val runtime = syntheticRuntime(Executor { if (holdDecode) heldDecodes.add(it) else it.run() },
        passThroughSegments(onFlush = { flushes.incrementAndGet() })) { if (decodeFails) error("synthetic decode failure") else "word" }
    private var opened = 0
    private var recorderFails = false
    private val outputs = mutableListOf<TakeOutput>()
    private val engine = Engine.prepared(runtime)
    private val opener = TakeOpener { start ->
        if (recorderFails) error("synthetic recorder failure")
        opened++
        outputs += start.output
        openTake(start, Recorder { input }, engine, { HistoryStore(File(folder, "history")) },
            Executor { if (holdHistory) heldHistory.add(it) else it.run() })
    }
    private val controllers = mutableMapOf<TakeController, Boolean>()
    private fun controllerOn(host: Host) =
        TakeController(host, scheduler, opener, EditorPort { live }, diagnostics, rotations, MicrophoneOwner, log).also { controllers[it] = false }
    private val controller = controllerOn(host)

    @get:Rule val owner = FreeMicrophoneOwner()

    @Before fun observeMicrophone() { MicrophoneOwner.observe(controller.microphoneOwnerListener) }

    private fun destroy(controller: TakeController) {
        if (controllers.put(controller, true) == true) return
        controller.beginDestroy()
        MicrophoneOwner.remove(controller.microphoneOwnerListener)
        controller.finishDestroy()
    }

    @After fun releaseMicrophone() {
        scheduler.holdForeignPosts = false
        input.releaseGate?.countDown()
        runHeldDecodes()
        runHeldHistory()
        controllers.keys.toList().forEach { destroy(it) }
        owner.free(listOf(input), ::await)
        scheduler.drain()
        runtime.close().join()
        folder.deleteRecursively()
    }

    private fun await(condition: () -> Boolean) = awaitTake(step = scheduler::drain, condition = condition)

    private fun openPanel() {
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
    }

    @Test fun openingThePanelOnAnEditorStartsOneTakeAndShowsRecording() {
        openPanel()
        assertEquals(1, opened)
        assertTrue(controller.takeActive)
        assertTrue(MicrophoneOwner.state().occupied)
        assertEquals("until the platform recording has started", R.string.status_opening, host.frames.last().status)
        scheduler.drain()
        assertEquals(R.string.status_recording, host.frames.last().status)
        assertTrue(host.frames.last().stopGlyph)
        controller.inputViewStart()
        assertEquals(1, opened)
    }

    @Test fun stopWritesTheTextOnceIntoTheStartingFieldAndReturnsToTheKeyboard() {
        openPanel()
        scheduler.drain()
        input.say()
        await { host.frames.last().preview == "word" }
        assertEquals("nothing is written before Stop", emptyList<String>(), field.written)
        controller.microphonePressed()
        assertEquals(R.string.status_finishing, host.frames.last().status)
        await { host.returns == 1 }
        assertEquals(listOf("word"), field.written)
        await { !controller.takeActive && !MicrophoneOwner.state().occupied }
        assertEquals(R.string.status_idle, host.frames.last().status)
        assertTrue(host.frames.last().microphoneEnabled)
        assertFalse("an inserted take holds nothing", host.frames.last().held || host.frames.last().unableToInsert)
        assertEquals(null, host.frames.last().choice)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(1, host.returns)
        assertEquals(0, host.panelRequests)
    }

    @Test fun eachTakeHasItsOwnStartupTraceIdFromItsStartToItsEnd() {
        startupTrace = true
        assertEquals(null, controller.startupTake)
        openPanel()
        assertEquals("startup-1", controller.startupTake)
        assertEquals("the panel's geometry is observed for the take it opened", listOf<String?>("startup-1"), geometryTakes)
        scheduler.drain()
        input.say()
        await { host.frames.last().preview == "word" }
        controller.microphonePressed()
        await { !controller.takeActive && !MicrophoneOwner.state().occupied }
        assertEquals("an ended take leaves no id behind", null, controller.startupTake)
        controller.microphonePressed()
        assertTrue(controller.takeActive)
        assertEquals("startup-2", controller.startupTake)
    }

    @Test fun withoutTheMicrophonePermissionNoTakeStartsAndThePromptOpensOnce() {
        host.permission = false
        openPanel()
        assertEquals(0, opened)
        assertEquals(1, host.asked)
        assertEquals(R.string.status_no_permission, host.frames.last().status)
        controller.inputViewHidden()
        controller.editorEvent(EditorEvent.INPUT_VIEW_FINISH)
        controller.inputViewStart()
        assertEquals("asked once per service lifetime", 1, host.asked)
        assertEquals(R.string.status_no_permission, host.frames.last().status)
        assertFalse(MicrophoneOwner.state().occupied)
    }

    @Test fun aTracedEventReadsTheRotationOnlyWhenATraceIsAttached() {
        controller.rotationEvent(RotationEvent.WINDOW_SHOWN)
        assertEquals(0, rotations.observed)
        controller.editorEvent(EditorEvent.WINDOW_HIDDEN)
        assertEquals("an editor event reads it once, traced or not", 1, rotations.observed)
        val file = File(folder, "trace.jsonl")
        val trace = RotationTrace(file)
        diagnostics.attach(trace)
        controller.rotationEvent(RotationEvent.WINDOW_SHOWN)
        assertEquals(2, rotations.observed)
        assertTrue(trace.flush())
        val row = JSONObject(file.readLines().single())
        assertEquals("WINDOW_SHOWN", row.getString("event"))
        assertFalse(row.getBoolean("active"))
        assertFalse(row.getBoolean("authority"))
        assertEquals(0, row.getInt("rotation"))
        assertFalse("no view and no take yet", row.has("view") || row.has("take"))
    }

    private fun historyRows() = HistoryStore(File(folder, "history")).list()

    private fun recordingWithSpeech() {
        openPanel()
        scheduler.drain()
        input.say()
        await { host.frames.last().preview == "word" }
    }

    private fun awaitTakeEnded() = await { !controller.takeActive && !MicrophoneOwner.state().occupied }

    private fun rotateAndSettle() {
        rotations.changes++
        controller.panelCreated()
        controller.render()
        controller.settleAfterRotation()
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
        assertTrue(controller.takeActive)
    }

    private fun stoppedWithAWriteNotSeenAtOnce() {
        recordingWithSpeech()
        rotateAndSettle()
        field.shows = false
        controller.microphonePressed()
        awaitTakeEnded()
        assertEquals(listOf("word"), field.written)
        assertEquals("idle, and the microphone stays off until the second look", R.string.status_idle, host.frames.last().status)
        assertFalse(host.frames.last().microphoneEnabled)
        assertFalse(host.frames.last().held)
        assertEquals(0, host.returns)
    }

    @Test fun aTakeWithoutARotationHoldIsNotReadBack() {
        field.shows = false
        recordingWithSpeech()
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), field.written)
        assertEquals("only the read before the write, for the leading space", 1, field.reads)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertFalse(host.frames.last().held)
        assertEquals(R.string.status_idle, host.frames.last().status)
        assertTrue(host.frames.last().microphoneEnabled)
    }

    @Test fun aWriteTheReadBackNeverSeesIsHeldAsUnconfirmedAt100MsAndNotAt99() {
        stoppedWithAWriteNotSeenAtOnce()
        val before = host.frames.size
        val reads = field.reads
        scheduler.advance(99)
        assertEquals("nothing is decided before the second look", before, host.frames.size)
        assertEquals("the field is not read before the second look", reads, field.reads)
        scheduler.advance(1)
        val frame = host.frames.last()
        assertTrue(frame.held)
        assertTrue("Insertion uncertain, not \"not inserted\"", frame.uncertain)
        assertEquals(R.string.status_unconfirmed, frame.status)
        assertEquals("word", frame.preview)
        assertEquals(0, host.returns)
        assertTrue(historyRows().single().delivery != HistoryDelivery.ACCEPTED)
        controller.onSafeAction()
        assertEquals(listOf("word"), host.copied)
        assertEquals(1, host.returns)
        assertEquals(listOf("word"), field.written)
    }

    @Test fun aWriteSeenAtTheSecondLookCountsAsInsertedAt100MsAndNotAt99() {
        stoppedWithAWriteNotSeenAtOnce()
        assertTrue(historyRows().single().delivery != HistoryDelivery.ACCEPTED)
        field.shows = true
        val before = host.frames.size
        val reads = field.reads
        scheduler.advance(99)
        assertEquals("nothing is decided before the second look", before, host.frames.size)
        assertEquals("the field is not read before the second look", reads, field.reads)
        assertEquals(0, host.returns)
        scheduler.advance(1)
        assertEquals(1, host.returns)
        assertFalse(host.frames.last().held)
        assertEquals(R.string.status_idle, host.frames.last().status)
        assertTrue(host.frames.last().microphoneEnabled)
        assertEquals("the receipt the rejected-for-now write left is corrected", HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(listOf("word"), field.written)
    }

    @Test fun screenOffDuringTheReadBackWaitHoldsNothing() {
        stoppedWithAWriteNotSeenAtOnce()
        controller.screenOff()
        scheduler.advance(100)
        val frame = host.frames.last()
        assertFalse(frame.held)
        assertEquals("", frame.preview)
        assertTrue(frame.unableToInsert)
        assertEquals(R.string.status_unable_insert, frame.status)
        assertEquals(0, host.returns)
    }

    @Test fun aFailedStartAfterACompletedTakeDoesNotRefuseLaterStarts() {
        recordingWithSpeech()
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
        recorderFails = true
        controller.microphonePressed()
        scheduler.drain()
        assertFalse(controller.takeActive)
        assertEquals(R.string.status_failed, host.frames.last().status)
        assertTrue(host.frames.last().microphoneEnabled)
        await { !MicrophoneOwner.state().occupied }
        recorderFails = false
        controller.microphonePressed()
        assertTrue(controller.takeActive)
        scheduler.drain()
        assertEquals(R.string.status_recording, host.frames.last().status)
        assertEquals(2, opened)
    }

    @Test fun callbacksOfAnEarlierTakeChangeNothingOnceTheNextTakeStarted() {
        recordingWithSpeech()
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
        controller.microphonePressed()
        scheduler.drain()
        assertEquals(2, opened)
        assertEquals(R.string.status_recording, host.frames.last().status)
        val shown = host.frames.last()
        val earlier = outputs.first()
        earlier.preview("earlier take")
        earlier.captureReleaseFailed()
        assertFalse("no authority for a take that is not the newest", earlier.commit("earlier take"))
        assertFalse(earlier.returnToKeyboard())
        earlier.finished(TakeResult(TakeOutcome.COMMIT_REJECTED, "earlier take", emptyMap()), ByteArray(0))
        scheduler.drain()
        assertEquals(shown, host.frames.last())
        assertTrue(controller.takeActive)
        assertEquals(listOf("word"), field.written)
        assertEquals(1, host.returns)
        input.say()
        await { host.frames.last().preview == "word" }
        controller.microphonePressed()
        await { host.returns == 2 }
        assertEquals(listOf("word", " word"), field.written)
    }

    @Test fun theOrdinaryTakeCallsItsPortsInTableOrder() {
        val table = listOf<Triple<String, () -> Unit, List<String>>>(
            Triple("input starts on the editor", { controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD) },
                listOf("status:opening")),
            Triple("the panel is shown", { controller.inputViewStart(); controller.editorEvent(EditorEvent.INPUT_VIEW_START) },
                listOf("status:idle", "status:opening")),
            Triple("the platform recording started", { scheduler.drain() },
                listOf("status:recording")),
            Triple("speech", { input.say(); await { host.frames.last().preview == "word" } },
                emptyList()),
            Triple("Stop", { controller.microphonePressed() },
                listOf("status:finishing")),
            Triple("text prepared", { await { host.returns == 1 }; awaitTakeEnded() },
                listOf("write:word", "return", "status:idle")),
        )
        table.forEach { (step, input, expected) ->
            effects.clear()
            input()
            assertEquals(step, expected, effects.toList())
        }
    }

    @Test fun aHandBackThatEndsTheInputAtOnceDoesNotUndoTheInsertedTake() {
        recordingWithSpeech()
        host.duringReturn = {
            controller.inputViewHidden()
            controller.editorEvent(EditorEvent.INPUT_VIEW_FINISH)
            controller.inputFinish()
        }
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(R.string.status_idle, host.frames.last().status)
        assertFalse(host.frames.last().unableToInsert)
        assertFalse(host.frames.last().held)
    }

    @Test fun anEditorReadThatEndsTheInputWritesNothing() {
        recordingWithSpeech()
        field.duringRead = { field.duringRead = {}; controller.inputFinish() }
        controller.microphonePressed()
        awaitTakeEnded()
        assertEquals(1, field.reads)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(0, host.returns)
        assertTrue(historyRows().single().delivery != HistoryDelivery.ACCEPTED)
    }

    @Test fun aCommitOffTheTakesThreadWritesNothing() {
        recordingWithSpeech()
        controller.microphonePressed()
        scheduler.wrongThread = true
        awaitTakeEnded()
        scheduler.wrongThread = false
        assertEquals(0, field.reads)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(0, host.returns)
        assertTrue("the text is not lost: the panel holds it", host.frames.last().held)
    }

    @Test fun afterEveryInputThePanelShowsTheTakesState() {
        val inputs = listOf<Pair<String, () -> Unit>>(
            "input starts on the editor" to { controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD) },
            "the panel is shown" to { controller.inputViewStart(); controller.editorEvent(EditorEvent.INPUT_VIEW_START) },
            "the platform recording started" to { scheduler.drain() },
            "speech" to { input.say(); await { host.frames.last().preview == "word" } },
            "rotation" to { rotateAndSettle() },
            "Stop" to { field.shows = false; controller.microphonePressed() },
            "text prepared" to { awaitTakeEnded() },
            "one millisecond before the second look" to { scheduler.advance(99) },
            "the second look" to { scheduler.advance(1) },
        )
        inputs.forEach { (step, input) ->
            input()
            val shown = host.frames.last()
            controller.render()
            assertEquals(step, shown, host.frames.last())
        }
        assertTrue(host.frames.last().held)
    }

    private fun status(on: Host = host) = STATUS.getValue(on.frames.last().status)

    private fun hidePanel() {
        controller.inputViewHidden()
        controller.editorEvent(EditorEvent.INPUT_VIEW_FINISH)
    }

    private fun restartInput(retention: EditorRetention = EditorRetention.ELIGIBLE, field: FieldIdentity = FIELD) =
        controller.inputStart(retention, FIELD_PACKAGE, field)

    private fun awaitInterruptedInHistory() {
        awaitTakeEnded()
        await { historyRows().singleOrNull()?.completion == HistoryCompletion.INTERRUPTED }
        assertEquals("word", historyRows().single().text)
    }

    private fun assertNothingWritten() {
        assertEquals(emptyList<String>(), field.written)
        assertEquals(0, host.returns)
    }

    private fun awaitOutcomeThenDiscardHeld() {
        await { !MicrophoneOwner.state().occupied && host.frames.last().microphoneEnabled }
        if (host.frames.last().held) controller.onDiscardAction()
    }

    @Test fun anInputRestartWithoutARotationInterruptsAtOnceIntoHistoryOnly() {
        recordingWithSpeech()
        restartInput()
        assertEquals("at once, while the microphone is released", "stopping", status())
        assertFalse(host.frames.last().stopGlyph)
        assertFalse(host.frames.last().microphoneEnabled)
        assertEquals("", host.frames.last().preview)
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertTrue("the text is not lost: the panel holds it", host.frames.last().held)
        assertEquals("unable_history", status())
        assertEquals("word", host.frames.last().preview)
        assertEquals(1, opened)
        controller.onDiscardAction()
        assertFalse(MicrophoneOwner.state().explicitStartRequired)
        hidePanel()
        controller.inputViewStart()
        assertEquals("the panel shown again starts nothing until the microphone is pressed", 1, opened)
        controller.microphonePressed()
        assertEquals(2, opened)
    }

    @Test fun aHideAndAnotherFieldWithoutARotationInterruptAtOnceAndThePanelThereStartsNoTake() {
        recordingWithSpeech()
        hidePanel()
        assertEquals("stopping", status())
        restartInput(field = OTHER_FIELD)
        controller.inputViewStart()
        awaitInterruptedInHistory()
        scheduler.drain()
        assertNothingWritten()
        assertEquals("an interruption latches the automatic start", 1, opened)
        assertFalse(controller.takeActive)
    }

    @Test fun anEditorRestartingInputRightAfterStopSendsTheResultToHistoryOnly() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        controller.chooseStop()
        assertEquals("finishing", status())
        hidePanel()
        controller.inputFinish()
        restartInput()
        controller.inputViewStart()
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertTrue(host.frames.last().held || host.frames.last().unableToInsert)
    }

    @Test fun aHideOverridesAnOpenRecordingChoiceAndKeepsThePausedAudioInHistory() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        assertEquals(PanelChoice.RECORDING, host.frames.last().choice)
        hidePanel()
        assertEquals(null, host.frames.last().choice)
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aLockWhilePausedStopsAndUnlockResumesNothing() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        controller.screenOff()
        awaitInterruptedInHistory()
        restartInput()
        controller.inputViewStart()
        scheduler.drain()
        assertEquals(1, opened)
        assertFalse(controller.takeActive)
        assertEquals(null, host.frames.last().choice)
        assertNothingWritten()
    }

    @Test fun aLockInterruptsIntoHistoryAndUnlockDoesNotResumeCapture() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        controller.screenOff()
        assertEquals("stopping", status())
        assertTrue("until the platform released it", MicrophoneOwner.state().occupied)
        assertNothingWritten()
        gate.countDown()
        awaitInterruptedInHistory()
        await { host.frames.last().unableToInsert }
        assertFalse("a lock never keeps the text in the panel", host.frames.last().held)
        assertEquals("", host.frames.last().preview)
        val saved = historyRows().single()
        restartInput()
        controller.inputViewStart()
        scheduler.drain()
        assertEquals(1, opened)
        assertFalse(MicrophoneOwner.state().occupied)
        assertEquals(listOf(saved.id), historyRows().map { it.id })
        assertNothingWritten()
    }

    @Test fun aTakeActiveAtTheLockHoldsAndShowsNothingAfterUnlock() {
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { host.frames.last().preview == "word" }
        controller.screenOff()
        awaitTakeEnded()
        await { host.frames.last().microphoneEnabled }
        restartInput(EditorRetention.PASSWORD)
        controller.inputViewStart()
        scheduler.drain()
        val frame = host.frames.last()
        assertFalse(frame.held)
        assertEquals("", frame.preview)
        assertEquals(null, frame.choice)
        assertTrue(historyRows().isEmpty())
        assertEquals(1, opened)
        assertNothingWritten()
    }

    @Test fun aLockDuringTheStopWaitTurnsThePendingInsertIntoOneHistorySave() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        controller.microphonePressed()
        assertEquals("finishing", status())
        controller.screenOff()
        assertEquals("stopping", status())
        assertNothingWritten()
        gate.countDown()
        awaitInterruptedInHistory()
        await { host.frames.last().unableToInsert }
        assertEquals(1, flushes.get())
        assertNothingWritten()
    }

    @Test fun aLockAfterTheEditorAcceptedTheWriteNeitherUndoesNorRepeatsIt() {
        recordingWithSpeech()
        field.duringWrite = { field.duringWrite = {}; controller.screenOff() }
        controller.microphonePressed()
        awaitTakeEnded()
        await { historyRows().singleOrNull()?.delivery == HistoryDelivery.ACCEPTED }
        assertEquals(listOf("word"), field.written)
        assertEquals(1, flushes.get())
        assertEquals("word", historyRows().single().text)
        assertFalse(host.frames.last().held)
        controller.screenOff()
        scheduler.drain()
        assertEquals(listOf("word"), field.written)
    }

    @Test fun anUnexpectedCaptureEndFinishesTheAcceptedSpeechIntoHistoryOnly() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        input.endUnexpectedly()
        assertEquals("the end is delivered on the take's thread, not on the recorder's", "recording", status())
        scheduler.drain()
        assertEquals("stopping", status())
        assertTrue(MicrophoneOwner.state().occupied)
        assertNothingWritten()
        gate.countDown()
        awaitInterruptedInHistory()
        assertEquals(1, flushes.get())
        assertTrue(host.frames.last().held)
        assertEquals(1, opened)
        assertNothingWritten()
    }

    @Test fun anUnexpectedEndQueuedBehindStopStillInterruptsIntoHistory() {
        recordings = true
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        assertTrue("this take's audio would be saved", host.frames.last().banner)
        input.endUnexpectedly()
        controller.microphonePressed()
        assertEquals("finishing", status())
        scheduler.drain()
        assertEquals("stopping", status())
        gate.countDown()
        awaitInterruptedInHistory()
        assertEquals(1, flushes.get())
        assertNothingWritten()
        assertEquals("an interrupted take's audio is never offered for saving", 0, recordingSaves)
    }

    @Test fun anUnexpectedEndOverridesTheCancelChoiceAndTheMicrophoneStartsANewTake() {
        recordingWithSpeech()
        input.endUnexpectedly()
        controller.cancelAndReturn()
        assertEquals(null, host.frames.last().choice)
        assertEquals("stopping", status())
        awaitOutcomeThenDiscardHeld()
        assertEquals(HistoryCompletion.INTERRUPTED, historyRows().single().completion)
        controller.microphonePressed()
        assertEquals(2, opened)
        scheduler.drain()
        assertEquals("recording", status())
        input.say()
        await { host.frames.last().preview == "word" }
        assertTrue(controller.takeActive)
        assertNothingWritten()
    }

    @Test fun anEarlierTakesCaptureEndDeliveredAfterANewTakeStartedDoesNotInterruptIt() {
        recordingWithSpeech()
        scheduler.holdForeignPosts = true
        input.endUnexpectedly()
        val earlierEnd = scheduler.heldPosts.poll(2, TimeUnit.SECONDS)
        assertTrue("the capture end is delivered through the take scheduler", earlierEnd != null)
        scheduler.holdForeignPosts = false
        assertTrue(scheduler.heldPosts.isEmpty())
        controller.cancelAndReturn()
        assertEquals(null, host.frames.last().choice)
        awaitOutcomeThenDiscardHeld()
        MicrophoneOwner.requireExplicitStart()
        restartInput(EditorRetention.PASSWORD)
        controller.inputViewStart()
        assertEquals("an explicit start is required: the panel shown again starts nothing", 1, opened)
        controller.microphonePressed()
        assertEquals(2, opened)
        earlierEnd!!.run()
        scheduler.drain()
        input.say()
        await { host.frames.last().preview == "word" }
        assertEquals("recording", status())
        assertTrue(controller.takeActive)
        assertNothingWritten()
    }

    @Test fun anUnexpectedEndWithAnUnconfirmedReleaseNeedsTheRetryBeforeANewTake() {
        input.failedReleases = 1
        recordingWithSpeech()
        input.endUnexpectedly()
        await { MicrophoneOwner.state().releaseFailed && status() == "release_failed" }
        assertTrue(MicrophoneOwner.state().occupied)
        assertEquals(R.string.retry_release, host.frames.last().microphoneLabel)
        assertTrue(host.frames.last().microphoneEnabled)
        controller.microphonePressed()
        assertEquals(1, opened)
        await { !MicrophoneOwner.state().occupied }
        await { historyRows().singleOrNull()?.completion == HistoryCompletion.INTERRUPTED }
        assertEquals("word", historyRows().single().text)
        assertEquals(1, opened)
        assertNothingWritten()
        await { host.frames.last().microphoneEnabled }
        controller.microphonePressed()
        assertEquals(2, opened)
        assertTrue(controller.takeActive)
    }

    @Test fun aBusyMicrophoneLeftByADestroyedControllerIsShownRetriedAndNeverStartsATakeByItself() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        input.failedReleases = 1
        recordingWithSpeech()
        val saved = historyRows().single()
        hidePanel()
        assertEquals("", host.frames.last().preview)
        destroy(controller)
        gate.countDown()
        await { MicrophoneOwner.state().releaseFailed }
        assertEquals(1, opened)

        val replacementHost = Host()
        val replacement = controllerOn(replacementHost)
        MicrophoneOwner.observe(replacement.microphoneOwnerListener)
        replacement.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        replacement.inputViewStart()
        scheduler.drain()
        assertEquals("release_failed", status(replacementHost))
        assertEquals(R.string.retry_release, replacementHost.frames.last().microphoneLabel)
        assertEquals(1, opened)
        replacement.microphonePressed()
        assertEquals("stopping", status(replacementHost))
        await { !MicrophoneOwner.state().occupied && status(replacementHost) == "idle" }
        assertEquals("the freed microphone starts nothing by itself", 1, opened)
        replacement.inputViewStart()
        assertEquals("nor does the panel shown again", 1, opened)
        assertEquals(emptyList<String>(), field.written)
        replacement.microphonePressed()
        assertEquals(2, opened)
        scheduler.drain()
        assertEquals("recording", status(replacementHost))
        input.say()
        await { replacementHost.frames.last().preview == "word" }
        assertEquals("a private field's take is not kept", listOf(saved.id), historyRows().map { it.id })
        assertEquals(emptyList<String>(), field.written)
        assertEquals(0, host.returns + replacementHost.returns)
    }

    @Test fun aRequiredExplicitStartLatchesTheAutomaticStartUntilTheMicrophoneIsPressed() {
        MicrophoneOwner.requireExplicitStart()
        openPanel()
        assertEquals(0, opened)
        assertEquals("idle", status())
        assertTrue(host.frames.last().microphoneEnabled)
        hidePanel()
        MicrophoneOwner.acceptExplicitStart()
        controller.inputViewStart()
        assertEquals("latched for this controller until the press", 0, opened)
        controller.microphonePressed()
        assertEquals(1, opened)
        assertFalse("the press accepted the explicit start", MicrophoneOwner.state().explicitStartRequired)
    }

    @Test fun anInterruptionCallsItsPortsInTableOrder() {
        val table = listOf<Triple<String, () -> Unit, List<String>>>(
            Triple("open and speak", { recordingWithSpeech() },
                listOf("status:opening", "status:idle", "status:opening", "status:recording")),
            Triple("the panel is hidden", { hidePanel() },
                listOf("status:stopping")),
            Triple("the window is hidden and the input ends", { controller.windowHidden(); controller.inputFinish() },
                emptyList()),
            Triple("the microphone is released and the text saved", { awaitInterruptedInHistory(); scheduler.drain() },
                listOf("status:unable_insert", "status:unable_history")),
            Triple("the panel is shown again", { restartInput(); controller.inputViewStart(); scheduler.drain() },
                emptyList()),
            Triple("Discard text", { controller.onDiscardAction() },
                listOf("status:idle")),
            Triple("the microphone", { controller.microphonePressed(); scheduler.drain() },
                listOf("status:opening", "status:recording")),
        )
        table.forEach { (step, input, expected) ->
            effects.clear()
            input()
            assertEquals(step, expected, effects.toList())
        }
        assertNothingWritten()
        assertEquals(2, opened)
    }

    private fun frame() = host.frames.last()

    private fun assertIdlePanel() {
        val frame = frame()
        assertEquals("no choice after Discard", null, frame.choice)
        assertEquals("idle", status())
        assertEquals("", frame.preview)
        assertTrue("the microphone is ready for a new take", frame.microphoneEnabled)
        assertEquals(R.string.start_recording, frame.microphoneLabel)
        assertEquals(R.string.back_to_keyboard, frame.backLabel)
        assertFalse(frame.stopGlyph || frame.preparing || frame.held || frame.unableToInsert || frame.ringLive)
    }

    private fun awaitDiscardFinal() {
        awaitTakeEnded()
        runHeldDecodes()
        await { historyRows().isEmpty() }
        scheduler.drain()
        assertTrue("a discard leaves nothing in History", historyRows().isEmpty())
        assertNothingWritten()
        assertEquals("no new take by itself", 1, opened)
    }

    private fun awaitTextPrepared() {
        await { historyRows().singleOrNull()?.completion == HistoryCompletion.COMPLETE }
        scheduler.drain()
    }

    @Test fun cancelWhileRecordingPausesTheTakeAndContinueResumesTheSameTake() {
        recordingWithSpeech()
        await { historyRows().size == 1 }
        val saved = historyRows().single().id
        controller.cancelAndReturn()
        assertEquals(PanelChoice.RECORDING, frame().choice)
        assertEquals("paused", status())
        assertEquals("Back is the safe action", R.string.continue_recording, frame().backLabel)
        assertFalse(frame().microphoneEnabled)
        assertFalse(frame().ringLive)
        assertEquals(1, input.stops.get())
        assertEquals(0, input.releases.get())
        assertTrue("paused, the microphone stays this take's", MicrophoneOwner.state().occupied)
        input.say()
        scheduler.drain()
        assertEquals("word", frame().preview)
        controller.onSafeAction()
        assertEquals(null, frame().choice)
        assertEquals(2, input.starts.get())
        assertEquals("recording", status())
        assertTrue(frame().microphoneEnabled && frame().stopGlyph && frame().ringLive)
        input.say()
        await { frame().preview == "word word" }
        assertEquals(saved, historyRows().single().id)
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word word"), field.written)
        assertEquals(saved, historyRows().single().id)
        assertEquals(1, input.releases.get())
        assertEquals(1, opened)
        assertEquals("the choice is the panel's own: nothing else is asked for", 0, host.panelRequests)
    }

    @Test fun systemBackAndTheBackArrowOnAnOpenChoiceContinueRecording() {
        recordingWithSpeech()
        assertTrue(controller.backKey())
        assertEquals(PanelChoice.RECORDING, frame().choice)
        assertEquals(R.string.continue_recording, frame().backLabel)
        assertTrue(controller.backKey())
        assertEquals("Back is the safe default", null, frame().choice)
        assertEquals(2, input.starts.get())
        controller.cancelAndReturn()
        assertEquals(PanelChoice.RECORDING, frame().choice)
        controller.cancelAndReturn()
        assertEquals(null, frame().choice)
        assertEquals(3, input.starts.get())
        assertEquals(0, input.releases.get())
        input.say()
        await { frame().preview == "word word" }
        assertTrue(controller.takeActive)
        assertEquals("recording", status())
        assertNothingWritten()
        assertEquals(1, historyRows().size)
    }

    @Test fun aPanelCreatedAgainShowsTheOpenChoiceAndThePauseStays() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        val shown = frame()
        controller.panelCreated()
        controller.render()
        assertEquals(shown, frame())
        assertEquals(PanelChoice.RECORDING, frame().choice)
        assertEquals("paused", status())
        assertEquals(1, input.starts.get())
        controller.onSafeAction()
        assertEquals(2, input.starts.get())
        assertEquals(0, input.releases.get())
        assertEquals("recording", status())
    }

    @Test fun stopAndInsertOnTheChoiceInsertsOnceLikeStop() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        effects.clear()
        controller.chooseStop()
        assertEquals(null, frame().choice)
        assertEquals("finishing", status())
        assertTrue(frame().preparing)
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("status:finishing", "write:word", "return", "status:idle"), effects.toList())
        assertEquals(listOf("word"), field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(1, input.releases.get())
        assertEquals(0, host.panelRequests)
    }

    @Test fun discardOnThePausedChoiceIsFinalAtOnceAndLeavesTheIdlePanel() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        await { historyRows().size == 1 }
        holdDecode = true
        input.say()
        await { heldDecodes.isNotEmpty() }
        controller.cancelAndReturn()
        controller.onDiscardAction()
        assertEquals("at once", null, frame().choice)
        assertEquals("", frame().preview)
        assertEquals("until the platform released the microphone", "stopping", status())
        assertFalse(frame().microphoneEnabled)
        assertTrue(controller.takeActive)
        gate.countDown()
        awaitDiscardFinal()
        assertIdlePanel()
        assertEquals(1, input.releases.get())
        assertEquals("the panel stays", 0, host.returns)
        hidePanel()
        controller.inputViewStart()
        assertEquals(1, opened)
        controller.microphonePressed()
        assertEquals(2, opened)
    }

    @Test fun discardOnTheFinishingChoiceIsFinalAtOnceAndLeavesTheIdlePanel() {
        recordingWithSpeech()
        holdDecode = true
        controller.microphonePressed()
        controller.cancelAndReturn()
        assertEquals(PanelChoice.FINISHING, frame().choice)
        assertEquals("finishing_choice", status())
        controller.onDiscardAction()
        assertEquals(null, frame().choice)
        awaitDiscardFinal()
        assertIdlePanel()
        scheduler.advance(10_000)
        assertIdlePanel()
        assertNothingWritten()
        assertTrue(historyRows().isEmpty())
    }

    @Test fun discardOnTheFinishingChoiceDropsTheTextThatWaitedForIt() {
        recordingWithSpeech()
        controller.microphonePressed()
        controller.cancelAndReturn()
        awaitTextPrepared()
        assertNothingWritten()
        controller.onDiscardAction()
        awaitDiscardFinal()
        assertIdlePanel()
    }

    @Test fun aPanelShownOnARecreatedEditorRightAfterADiscardIsIdleAndStartsNoTake() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        controller.onDiscardAction()
        rotations.changes++
        controller.panelCreated()
        controller.render()
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, OTHER_FIELD)
        controller.inputViewStart()
        scheduler.advance(ROTATION_SETTLE_MS)
        awaitDiscardFinal()
        assertIdlePanel()
        assertEquals(0, host.panelRequests)
    }

    @Test fun discardInAPrivateFieldIsFinalAtOnceAndKeepsThePrivateLine() {
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        controller.cancelAndReturn()
        controller.onDiscardAction()
        awaitDiscardFinal()
        assertIdlePanel()
        assertEquals(R.string.retention_field_off, frame().notice)
    }

    @Test fun cancelDuringTheStopWaitHoldsThePreparedTextUntilKept() {
        recordingWithSpeech()
        controller.microphonePressed()
        controller.cancelAndReturn()
        assertEquals(PanelChoice.FINISHING, frame().choice)
        assertEquals("finishing_choice", status())
        assertEquals("Back is the safe action", R.string.keep_finishing, frame().backLabel)
        assertFalse("the choice replaces the Preparing arc", frame().preparing)
        awaitTextPrepared()
        assertNothingWritten()
        controller.onSafeAction()
        assertEquals(null, frame().choice)
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals("idle", status())
        assertEquals("the Stop wait is not paused: only Stop stopped the recording", 1, input.stops.get())
    }

    @Test fun systemBackOnTheFinishingChoiceKeepsFinishing() {
        recordingWithSpeech()
        controller.microphonePressed()
        assertTrue(controller.backKey())
        assertEquals(PanelChoice.FINISHING, frame().choice)
        awaitTextPrepared()
        assertNothingWritten()
        assertTrue(controller.backKey())
        assertEquals(null, frame().choice)
        await { host.returns == 1 }
        assertEquals(listOf("word"), field.written)
    }

    @Test fun withoutATakeTheBackArrowHandsBackAndSystemBackIsLeftToAndroid() {
        host.permission = false
        openPanel()
        assertEquals(0, opened)
        assertFalse(controller.backKey())
        assertEquals(0, host.returns)
        controller.cancelAndReturn()
        assertEquals(1, host.returns)
        host.permission = true
        controller.microphonePressed()
        scheduler.drain()
        controller.cancelAndReturn()
        controller.onDiscardAction()
        awaitTakeEnded()
        assertFalse(controller.backKey())
        controller.cancelAndReturn()
        assertEquals(2, host.returns)
        assertEquals(1, opened)
    }

    @Test fun onAnInterruptedTakeSystemBackDoesNothingAndTheBackArrowOnlyLeaves() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        hidePanel()
        assertTrue(controller.takeActive)
        val shown = frame()
        assertTrue(controller.backKey())
        assertEquals(shown, frame())
        assertEquals(0, host.returns)
        controller.cancelAndReturn()
        assertEquals(1, host.returns)
        assertEquals(shown, frame())
        assertEquals(null, frame().choice)
        gate.countDown()
        awaitInterruptedInHistory()
        assertEquals(emptyList<String>(), field.written)
        assertEquals(1, input.stops.get())
    }

    @Test fun theChoiceActionsDoNothingWithoutTheChoiceThatOffersThem() {
        recordingWithSpeech()
        val recording = frame()
        controller.onSafeAction()
        controller.chooseStop()
        controller.onDiscardAction()
        assertEquals(recording, frame())
        assertTrue(controller.takeActive)
        assertEquals(0, input.stops.get())
        controller.microphonePressed()
        controller.cancelAndReturn()
        val choice = frame()
        controller.chooseStop()
        assertEquals(choice, frame())
        awaitTextPrepared()
        assertNothingWritten()
        controller.onSafeAction()
        await { host.returns == 1 }
        assertEquals(listOf("word"), field.written)
    }

    @Test fun aSecondStopDuringTheStopWaitOrItsChoiceChangesNothing() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        controller.microphonePressed()
        val finishing = frame()
        controller.microphonePressed()
        assertEquals(finishing, frame())
        controller.cancelAndReturn()
        val choice = frame()
        controller.microphonePressed()
        assertEquals(choice, frame())
        gate.countDown()
        awaitTextPrepared()
        assertNothingWritten()
        controller.cancelAndReturn()
        await { host.returns == 1 }
        assertEquals(listOf("word"), field.written)
        assertEquals(1, input.stops.get())
    }

    @Test fun aTakeThatCannotPauseIsInterruptedInsteadOfPaused() {
        recordingWithSpeech()
        input.stopFails = true
        controller.cancelAndReturn()
        assertEquals(null, frame().choice)
        assertEquals("stopping", status())
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aPausedTakeThatCannotResumeIsInterruptedIntoHistory() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        input.restartFails = true
        controller.onSafeAction()
        assertEquals(null, frame().choice)
        assertEquals("stopping", status())
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertEquals(1, opened)
    }

    @Test fun backWhileADiscardedTakesMicrophoneIsStillReleasedOpensNoChoice() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        controller.microphonePressed()
        controller.cancelAndReturn()
        controller.onDiscardAction()
        assertTrue(controller.takeActive)
        assertEquals("stopping", status())
        assertTrue(controller.backKey())
        assertEquals(null, frame().choice)
        assertEquals("stopping", status())
        assertFalse(frame().preparing)
        gate.countDown()
        awaitDiscardFinal()
        assertIdlePanel()
        controller.cancelAndReturn()
        assertEquals(0, host.returns)
        restartInput()
        controller.inputViewStart()
        controller.cancelAndReturn()
        assertEquals(1, host.returns)
        assertEquals(1, opened)
    }

    @Test fun screenOffWhileADiscardedTakesMicrophoneIsStillReleasedLeavesThePanelStoppingThenIdle() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        controller.cancelAndReturn()
        controller.onDiscardAction()
        assertTrue(controller.takeActive)
        assertEquals("stopping", status())
        assertTrue("the discarded take still shows as running until its release", frame().stopGlyph)
        assertEquals(R.string.discard_recording, frame().backLabel)
        controller.screenOff()
        assertEquals("stopping", status())
        assertFalse("the lock ends the running take on the panel", frame().stopGlyph)
        assertEquals(R.string.back_to_keyboard, frame().backLabel)
        assertEquals(null, frame().choice)
        gate.countDown()
        awaitDiscardFinal()
        assertIdlePanel()
        assertEquals(0, host.returns)
    }

    @Test fun theCancelChoicesCallTheirPortsInTableOrder() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        val table = listOf<Triple<String, () -> Unit, List<String>>>(
            Triple("open and speak", { recordingWithSpeech() },
                listOf("status:opening", "status:idle", "status:opening", "status:recording")),
            Triple("Back arrow", { controller.cancelAndReturn() },
                listOf("status:paused")),
            Triple("Continue recording", { controller.onSafeAction() },
                listOf("status:recording")),
            Triple("system Back", { controller.backKey() },
                listOf("status:paused")),
            Triple("Stop and insert", { controller.chooseStop() },
                listOf("status:finishing")),
            Triple("system Back in the Stop wait", { controller.backKey() },
                listOf("status:finishing_choice")),
            Triple("text prepared", { gate.countDown(); awaitTextPrepared() },
                emptyList()),
            Triple("Keep finishing", { controller.onSafeAction(); awaitTakeEnded() },
                listOf("status:finishing", "write:word", "return", "status:idle")),
        )
        table.forEach { (step, input, expected) ->
            effects.clear()
            input()
            assertEquals(step, expected, effects.toList())
        }
        assertEquals(1, host.returns)
    }

    private fun heldAfterARefusedWrite(retention: EditorRetention = EditorRetention.ELIGIBLE) {
        field.accepts = false
        controller.inputStart(retention, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        controller.microphonePressed()
        awaitTakeEnded()
        await { frame().held }
        assertEquals(listOf("word"), field.written)
        assertEquals(0, host.returns)
    }

    private fun assertHeld(status: String, text: String = "word") {
        val frame = frame()
        assertTrue(frame.held)
        assertEquals(status, status())
        assertEquals(text, frame.preview)
        assertEquals("no Cancel choice: the two actions are Copy text and Discard text", null, frame.choice)
        assertFalse(frame.stopGlyph || frame.preparing || frame.ringLive)
        assertFalse(controller.takeActive)
    }

    private fun assertCopyHandsOverTheTextAndLeaves(text: String = "word") {
        val returns = host.returns
        controller.onSafeAction()
        assertEquals(listOf(text), host.copied)
        assertEquals(returns + 1, host.returns)
        assertIdlePanel()
        assertFalse("the next panel records by itself", MicrophoneOwner.state().explicitStartRequired)
        controller.onSafeAction()
        assertEquals(listOf(text), host.copied)
    }

    @Test fun aWriteTheEditorRefusesHoldsTheTextAndSaysHistoryKeepsIt() {
        heldAfterARefusedWrite()
        assertHeld("unable_history")
        assertFalse(frame().uncertain)
        assertEquals(R.string.back_to_keyboard, frame().backLabel)
        assertEquals("word", historyRows().single().text)
        assertEquals(HistoryDelivery.REJECTED, historyRows().single().delivery)
        assertEquals(emptyList<HistoryNotice>(), host.notices)
        assertCopyHandsOverTheTextAndLeaves()
        assertEquals("Copy writes nothing into the field", listOf("word"), field.written)
        assertEquals(1, opened)
    }

    @Test fun aWriteThatThrowsHoldsTheText() {
        field.writeThrows = true
        recordingWithSpeech()
        controller.microphonePressed()
        awaitTakeEnded()
        await { frame().held }
        assertHeld("unable_history")
        assertEquals(0, host.returns)
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun aDecodeFailureWithoutTextSaysRecognitionFailedAndHoldsNothing() {
        decodeFails = true
        openPanel()
        scheduler.drain()
        input.say()
        controller.microphonePressed()
        awaitTakeEnded()
        await { status() == "failed" }
        assertFalse(frame().held || frame().unableToInsert)
        assertEquals("", frame().preview)
        assertTrue(frame().microphoneEnabled)
        assertEquals(R.string.retry_recording, frame().microphoneLabel)
        assertNothingWritten()
        controller.onSafeAction()
        assertEquals(emptyList<String>(), host.copied)
    }

    @Test fun heldTextOfAPrivateFieldIsNotSavedAndCopyStillHandsItOver() {
        heldAfterARefusedWrite(EditorRetention.PASSWORD)
        assertHeld("unable_unsaved")
        assertEquals(R.string.retention_field_off, frame().notice)
        assertTrue(historyRows().isEmpty())
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun heldTextWhoseHistorySaveFailedIsNotPromisedToHistory() {
        File(folder, "history").writeText("not a folder")
        heldAfterARefusedWrite()
        assertHeld("unable_unsaved")
        assertEquals(null, frame().notice)
        assertEquals(listOf(HistoryNotice.SAVE), host.notices.distinct())
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun aConnectionDeactivatedAfterARotationIsNeverWrittenAndTheTextIsHeld() {
        recordingWithSpeech()
        rotateAndSettle()
        field.dead = true
        controller.microphonePressed()
        awaitTakeEnded()
        await { frame().held }
        assertNothingWritten()
        assertHeld("unable_history")
        assertFalse("nothing was written: not an uncertain insert", frame().uncertain)
        assertTrue(historyRows().single().delivery != HistoryDelivery.ACCEPTED)
        assertEquals("word", historyRows().single().text)
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun discardTextDropsTheHeldTextCopiesNothingAndLeavesTheIdlePanel() {
        heldAfterARefusedWrite()
        controller.onDiscardAction()
        assertIdlePanel()
        assertEquals(emptyList<String>(), host.copied)
        assertEquals(0, host.returns)
        assertFalse(MicrophoneOwner.state().explicitStartRequired)
        assertEquals(1, opened)
        controller.onSafeAction()
        controller.onDiscardAction()
        assertEquals(emptyList<String>(), host.copied)
        assertIdlePanel()
        assertEquals("History keeps the take; only the panel's copy is gone", "word", historyRows().single().text)
    }

    @Test fun theFirstBackOnHeldTextOnlyWarnsAndTheSecondDiscardsAndLeaves() {
        heldAfterARefusedWrite()
        controller.cancelAndReturn()
        assertHeld("back_warning")
        assertEquals("the arrow says what the next press does", R.string.back_discard_text, frame().backLabel)
        assertEquals(0, host.returns)
        controller.cancelAndReturn()
        assertIdlePanel()
        assertEquals(1, host.returns)
        assertEquals("Back never copies", emptyList<String>(), host.copied)
        assertFalse(MicrophoneOwner.state().explicitStartRequired)
        assertEquals(1, opened)
    }

    @Test fun theSystemBackKeyOnHeldTextWarnsThenDiscardsLikeTheArrow() {
        heldAfterARefusedWrite()
        assertTrue(controller.backKey())
        assertHeld("back_warning")
        assertEquals(0, host.returns)
        assertTrue(controller.backKey())
        assertIdlePanel()
        assertEquals(1, host.returns)
        assertEquals(emptyList<String>(), host.copied)
        assertFalse("without held text or a take the key is Android's again", controller.backKey())
    }

    @Test fun copyAfterTheBackWarningStillCopiesAndHandsBack() {
        heldAfterARefusedWrite()
        controller.cancelAndReturn()
        assertHeld("back_warning")
        assertCopyHandsOverTheTextAndLeaves()
    }

    private fun theNextPanelRecordsAfter(leave: () -> Unit) {
        heldAfterARefusedWrite()
        leave()
        assertFalse(MicrophoneOwner.state().explicitStartRequired)
        assertEquals(1, opened)
        hidePanel()
        controller.inputFinish()
        openPanel()
        assertEquals("the next open records", 2, opened)
        assertTrue(controller.takeActive)
    }

    @Test fun afterCopyTheNextPanelRecordsByItself() = theNextPanelRecordsAfter { controller.onSafeAction() }

    @Test fun afterTheSecondBackTheNextPanelRecordsByItself() = theNextPanelRecordsAfter { controller.cancelAndReturn(); controller.cancelAndReturn() }

    @Test fun afterDiscardTextTheNextPanelRecordsByItself() = theNextPanelRecordsAfter { controller.onDiscardAction() }

    @Test fun aPanelShownAgainOverHeldTextStartsNoTakeAndKeepsTheText() {
        heldAfterARefusedWrite(EditorRetention.PASSWORD)
        controller.inputViewStart()
        assertHeld("unable_unsaved")
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        assertHeld("unable_unsaved")
        hidePanel()
        controller.inputFinish()
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, OTHER_FIELD)
        controller.inputViewStart()
        assertHeld("unable_unsaved")
        controller.microphonePressed()
        scheduler.drain()
        assertHeld("unable_unsaved")
        assertEquals(1, opened)
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun heldTextSurvivesARotationAndRotatingBack() {
        heldAfterARefusedWrite()
        repeat(2) {
            rotations.changes++
            controller.panelCreated()
            controller.render()
            controller.settleAfterRotation()
            controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
            controller.inputViewStart()
            scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
            assertHeld("unable_history")
        }
        assertEquals(1, opened)
        assertEquals(0, host.panelRequests)
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun aPanelCreatedAgainOrANewInputStartTakesTheBackWarningBack() {
        heldAfterARefusedWrite()
        controller.cancelAndReturn()
        assertHeld("back_warning")
        controller.panelCreated()
        controller.render()
        assertHeld("unable_history")
        assertEquals(R.string.back_to_keyboard, frame().backLabel)
        controller.cancelAndReturn()
        assertHeld("back_warning")
        assertEquals(0, host.returns)
        restartInput()
        assertHeld("unable_history")
        controller.inputViewStart()
        controller.cancelAndReturn()
        assertHeld("back_warning")
        assertEquals(0, host.returns)
    }

    @Test fun screenOffDropsTheHeldText() {
        heldAfterARefusedWrite()
        controller.screenOff()
        scheduler.drain()
        assertIdlePanel()
        controller.onSafeAction()
        assertEquals(emptyList<String>(), host.copied)
        assertEquals(0, host.returns)
        assertEquals("word", historyRows().single().text)
    }

    @Test fun anotherAppsEditorDropsTheHeldText() {
        heldAfterARefusedWrite()
        hidePanel()
        controller.inputFinish()
        assertTrue("hiding the panel keeps it", frame().held)
        controller.inputStart(EditorRetention.ELIGIBLE, OTHER_APP, OTHER_APP_FIELD)
        assertFalse(frame().held || frame().unableToInsert)
        assertEquals("idle", status())
        assertEquals("", frame().preview)
        controller.onSafeAction()
        assertEquals(emptyList<String>(), host.copied)
    }

    private fun assertNothingHeldOrShownInTheOtherApp() {
        awaitInterruptedInHistory()
        await { frame().unableToInsert && frame().microphoneEnabled }
        assertFalse(frame().held)
        assertEquals("", frame().preview)
        assertEquals("unable_insert", status())
        assertEquals(null, frame().choice)
        assertNothingWritten()
        controller.onSafeAction()
        assertEquals(emptyList<String>(), host.copied)
    }

    private fun anotherAppStartsInput() {
        hidePanel()
        controller.inputFinish()
        controller.inputStart(EditorRetention.ELIGIBLE, OTHER_APP, OTHER_APP_FIELD)
        controller.inputViewStart()
    }

    @Test fun anInterruptionByAnotherAppsInputHoldsAndShowsNothingThere() {
        recordingWithSpeech()
        anotherAppStartsInput()
        assertNothingHeldOrShownInTheOtherApp()
        assertEquals(1, opened)
    }

    @Test fun stopThenAnotherAppsInputWhileTheTextIsPreparedHoldsAndShowsNothingThere() {
        recordingWithSpeech()
        holdDecode = true
        controller.microphonePressed()
        anotherAppStartsInput()
        runHeldDecodes()
        assertNothingHeldOrShownInTheOtherApp()
    }

    @Test fun anotherAppsInputBetweenTheDecodeEndAndTheWriteHoldsAndShowsNothingThere() {
        recordingWithSpeech()
        holdDecode = true
        controller.microphonePressed()
        await { flushes.get() == 1 && heldDecodes.isNotEmpty() }
        runHeldDecodes()
        assertEquals("nothing is written yet", emptyList<String>(), field.written)
        anotherAppStartsInput()
        assertNothingHeldOrShownInTheOtherApp()
    }

    private fun interruptedIntoTheGap(retention: EditorRetention = EditorRetention.ELIGIBLE) {
        controller.inputStart(retention, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        holdDecode = true
        hidePanel()
        controller.windowHidden()
        await { !MicrophoneOwner.state().occupied && frame().unableToInsert }
        assertFalse(controller.takeActive)
        assertEquals("unable_insert", status())
        assertFalse("the microphone is not offered until the outcome is in", frame().microphoneEnabled)
        assertEquals(R.string.status_stopping_recording, frame().microphoneLabel)
        assertFalse(frame().held)
    }

    @Test fun aPanelShownAgainInTheGapOffersNoStart() {
        interruptedIntoTheGap()
        restartInput()
        controller.inputViewStart()
        assertFalse(frame().microphoneEnabled)
        hidePanel()
        controller.windowHidden()
        assertFalse(frame().microphoneEnabled)
        controller.cancelAndReturn()
        assertFalse(frame().microphoneEnabled)
        assertEquals(1, opened)
        runHeldDecodes()
        awaitInterruptedInHistory()
        await { frame().microphoneEnabled }
        assertNothingWritten()
    }

    @Test fun aMicrophonePressInTheGapStartsNothingAndTheOutcomeStillArrives() {
        interruptedIntoTheGap()
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        controller.microphonePressed()
        scheduler.drain()
        assertEquals(1, opened)
        assertFalse(controller.takeActive)
        runHeldDecodes()
        awaitInterruptedInHistory()
        await { frame().held }
        assertHeld("unable_history")
        assertEquals(1, opened)
        assertNothingWritten()
    }

    @Test fun onceTheOutcomeIsInTheMicrophoneStartsATakeAgain() {
        interruptedIntoTheGap()
        controller.inputStart(EditorRetention.ELIGIBLE, OTHER_APP, OTHER_APP_FIELD)
        controller.inputViewStart()
        assertFalse(frame().microphoneEnabled)
        runHeldDecodes()
        assertNothingHeldOrShownInTheOtherApp()
        assertEquals(R.string.start_recording, frame().microphoneLabel)
        controller.microphonePressed()
        assertEquals(2, opened)
        assertTrue(controller.takeActive)
    }

    @Test fun aLockInTheGapHoldsNothingAfterUnlock() {
        interruptedIntoTheGap()
        controller.screenOff()
        runHeldDecodes()
        awaitInterruptedInHistory()
        restartInput()
        controller.inputViewStart()
        scheduler.drain()
        assertFalse(frame().held)
        assertEquals("", frame().preview)
        assertNothingWritten()
        assertEquals(1, opened)
    }

    @Test fun aLockAfterStopWhileTheMicrophoneIsStillReleasedHoldsNothingAfterUnlock() {
        field.accepts = false
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        controller.microphonePressed()
        controller.screenOff()
        gate.countDown()
        awaitTakeEnded()
        await { frame().microphoneEnabled }
        restartInput(EditorRetention.PASSWORD)
        controller.inputViewStart()
        scheduler.drain()
        assertFalse(frame().held)
        assertEquals("", frame().preview)
        assertTrue(historyRows().isEmpty())
        controller.onSafeAction()
        assertEquals(emptyList<String>(), host.copied)
    }

    @Test fun anInterruptedTakeHoldsItsTextAndBackWarnsThenLeaves() {
        recordingWithSpeech()
        restartInput()
        controller.inputViewStart()
        awaitInterruptedInHistory()
        await { frame().held }
        assertHeld("unable_history")
        assertEquals(R.string.back_to_keyboard, frame().backLabel)
        controller.cancelAndReturn()
        assertHeld("back_warning")
        assertEquals(0, host.returns)
        controller.cancelAndReturn()
        assertEquals(1, host.returns)
        assertIdlePanel()
        assertEquals(1, opened)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(emptyList<String>(), host.copied)
    }

    @Test fun aPanelShownAgainInsideTheReadBackWaitSaysStoppingAndStartsNoTake() {
        stoppedWithAWriteNotSeenAtOnce()
        controller.inputViewStart()
        assertEquals("stopping", status())
        assertFalse(frame().microphoneEnabled)
        assertEquals(1, opened)
        controller.microphonePressed()
        assertEquals("no take starts before the second look", 1, opened)
        field.shows = true
        scheduler.advance(100)
        assertEquals(1, host.returns)
        assertFalse(frame().held)
        assertEquals("stopping", status())
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        hidePanel()
        controller.inputFinish()
        openPanel()
        assertEquals(2, opened)
    }

    @Test fun heldTextCallsItsPortsInTableOrder() {
        field.accepts = false
        val table = listOf<Triple<String, () -> Unit, List<String>>>(
            Triple("open and speak", { recordingWithSpeech() },
                listOf("status:opening", "status:idle", "status:opening", "status:recording")),
            Triple("Stop", { controller.microphonePressed() },
                listOf("status:finishing")),
            Triple("text prepared and refused", { awaitTakeEnded(); await { frame().held } },
                listOf("write:word", "status:idle", "status:unable_history")),
            Triple("Back arrow", { controller.cancelAndReturn() },
                listOf("status:back_warning")),
            Triple("Copy text", { controller.onSafeAction() },
                listOf("copy:word", "status:unable_insert", "status:idle", "return")),
        )
        table.forEach { (step, input, expected) ->
            effects.clear()
            input()
            assertEquals(step, expected, effects.toList())
        }
    }

    private fun turn() {
        rotations.changes++
        controller.panelCreated()
        controller.render()
        controller.settleAfterRotation()
    }

    private fun editorLeaves() {
        hidePanel()
        controller.windowHidden()
        controller.inputFinish()
    }

    private fun inputStartsOn(next: Field, retention: EditorRetention = EditorRetention.ELIGIBLE, app: String? = FIELD_PACKAGE,
                              identity: FieldIdentity? = FIELD) {
        live = next
        controller.inputStart(retention, app, identity)
        scheduler.drain()
    }

    private fun rotateHidden(retention: EditorRetention = EditorRetention.ELIGIBLE, identity: FieldIdentity? = FIELD): Field {
        turn()
        editorLeaves()
        return Field().also { inputStartsOn(it, retention, identity = identity) }
    }

    private fun showPanel() {
        controller.inputViewStart()
        scheduler.drain()
    }

    private fun platformReset() {
        turn()
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        showPanel()
    }

    private fun recreatedEditorTakesInput(): Field {
        scheduler.advance(95)
        editorLeaves()
        return Field().also { inputStartsOn(it) }
    }

    private fun assertHeldForTheRotation() {
        assertTrue("the take is kept", controller.takeActive)
        assertTrue(MicrophoneOwner.state().occupied)
        assertEquals("the microphone was not stopped", 0, input.stops.get())
        assertEquals("no text shows while the panel is away", "", frame().preview)
        assertFalse(frame().ringLive)
    }

    private fun stopAndAwaitTheHandBack() {
        controller.microphonePressed()
        await { host.returns == 1 }
        awaitTakeEnded()
    }

    private fun assertInterruptedAtOnce() {
        assertTrue("interrupted at once", status() == "stopping" || frame().unableToInsert)
        assertFalse(frame().stopGlyph)
    }

    private fun assertStoppingAsTheGapEnds(message: String = "at the end of the rotation gap") {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        try {
            scheduler.advance(1)
            assertEquals(message, "stopping", status())
        } finally {
            gate.countDown()
        }
    }

    @Test fun aRotationThatHidesThePanelKeepsTheTakeAndStopInsertsOnceIntoTheReturnedField() {
        recordingWithSpeech()
        val next = rotateHidden()
        assertHeldForTheRotation()
        assertEquals("the controller asks for its own panel, once", 1, host.panelRequests)
        input.say()
        await { historyRows().single().text == "word word" }
        scheduler.drain()
        assertEquals("speech in the hold is kept and not shown", "", frame().preview)
        assertEquals(emptyList<String>(), field.written + next.written)

        showPanel()
        assertEquals("recording", status())
        assertEquals("word word", frame().preview)
        assertTrue(frame().microphoneEnabled && frame().stopGlyph && frame().ringLive)
        scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
        assertTrue("the hold ended with the panel: no timer stops this take now", controller.takeActive)
        input.say()
        await { frame().preview == "word word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word word"), next.written)
        assertEquals("never into the connection the take started on", emptyList<String>(), field.written)
        assertEquals(1, input.starts.get())
        assertEquals(1, opened)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(1, host.panelRequests)
    }

    @Test fun aHoldWhosePanelNeverReturnsEndsTheTakeIntoHistoryAt3000MsAndNotAt2999() {
        recordingWithSpeech()
        val next = rotateHidden()
        scheduler.advance(2999)
        assertHeldForTheRotation()
        assertEquals("recording", status())
        assertStoppingAsTheGapEnds()
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
        showPanel()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertEquals(1, opened)
        assertEquals(1, input.starts.get())
        assertFalse(controller.takeActive)
    }

    @Test fun aHideAt999MsAfterThePanelReturnedIsStillTheRotationAndTheOneGapEndsIt() {
        recordingWithSpeech()
        rotateHidden()
        showPanel()
        scheduler.advance(999)
        hidePanel()
        assertHeldForTheRotation()
        scheduler.advance(2000)
        assertTrue("2999 ms after the first hold", controller.takeActive)
        assertEquals("recording", status())
        assertStoppingAsTheGapEnds("3000 ms after the first hold, not after the second")
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aHideOnceTheReturnedPanelSettledAt1000MsIsARealHideAndInterruptsAtOnce() {
        recordingWithSpeech()
        rotateHidden()
        showPanel()
        scheduler.advance(1000)
        val requests = host.panelRequests
        hidePanel()
        assertEquals("no clock moved: no hold after a plain hide", "stopping", status())
        scheduler.drain()
        assertEquals("and no panel is asked for", requests, host.panelRequests)
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aKeptEditorsRotationSettlesAt1000MsAndNotAt999() {
        recordingWithSpeech()
        turn()
        scheduler.advance(999)
        hidePanel()
        assertHeldForTheRotation()
        showPanel()
        assertEquals("recording", status())
        scheduler.advance(999)
        hidePanel()
        assertHeldForTheRotation()
        showPanel()
        scheduler.advance(1000)
        hidePanel()
        assertEquals("settled 1000 ms after the panel came back: a real hide", "stopping", status())
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aHideRightAfterARotationIsHeldOnlyUntilTheGapEnds() {
        recordingWithSpeech()
        turn()
        scheduler.advance(500)
        hidePanel()
        assertHeldForTheRotation()
        scheduler.advance(2999)
        assertTrue("the gap counts from the hide, the first hold", controller.takeActive)
        assertEquals("recording", status())
        assertStoppingAsTheGapEnds()
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun pixelOrderAKeptEditorKeepsTheTakeThroughThePlatformResetAndStopInsertsOnce() {
        recordingWithSpeech()
        platformReset()
        assertEquals("recording", status())
        scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
        assertTrue("the panel stayed visible: no gap applies", controller.takeActive)
        assertEquals("recording", status())
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word"), field.written)
        assertEquals(1, input.starts.get())
        assertEquals(0, host.panelRequests)
        assertEquals("idle", status())
    }

    @Test fun pixelOrderARecreatedEditorsLateHideIsHeldAndOnePanelRequestBringsTheTakeBack() {
        recordingWithSpeech()
        platformReset()
        val next = recreatedEditorTakesInput()
        assertHeldForTheRotation()
        assertEquals(1, host.panelRequests)
        showPanel()
        assertEquals("recording", status())
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertTrue(controller.takeActive)
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(1, input.starts.get())
    }

    private fun signalOrderHideAfterTheRecreatedEditorStarted(pumped: Boolean) {
        recordingWithSpeech()
        platformReset()
        scheduler.advance(200)
        hidePanel()
        controller.inputFinish()
        val next = Field()
        live = next
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        if (pumped) {
            scheduler.drain()
            assertEquals("the first request finds the panel visible and asks for nothing", 0, host.panelRequests)
        }
        hidePanel()
        controller.windowHidden()
        scheduler.drain()
        assertHeldForTheRotation()
        assertEquals(1, host.panelRequests)
        showPanel()
        assertEquals("recording", status())
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertTrue(controller.takeActive)
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(1, host.panelRequests)
    }

    @Test fun signalOrderAHideAfterTheRecreatedEditorStartedGetsThePanelBackAndStopInsertsOnceThere() =
        signalOrderHideAfterTheRecreatedEditorStarted(pumped = false)

    @Test fun signalOrderAHideAfterAViewStartWhoseRequestAlreadyRanAsksForThePanelAgain() =
        signalOrderHideAfterTheRecreatedEditorStarted(pumped = true)

    @Test fun noPanelIsAskedForOnceTheHoldEnded() {
        recordingWithSpeech()
        platformReset()
        scheduler.advance(ROTATION_HOLD_GAP_MS + 100)
        hidePanel()
        controller.windowHidden()
        scheduler.drain()
        assertEquals(0, host.panelRequests)
        assertInterruptedAtOnce()
    }

    @Test fun homeInsideTheRotationWindowAsksForNoPanelAndTheTakeEndsAtTheGap() {
        recordingWithSpeech()
        platformReset()
        editorLeaves()
        scheduler.drain()
        assertEquals(0, host.panelRequests)
        scheduler.advance(2999)
        assertTrue(controller.takeActive)
        assertEquals(0, host.panelRequests)
        assertStoppingAsTheGapEnds()
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertEquals(0, host.panelRequests)
    }

    @Test fun anotherAppsInputStartInsideTheRotationWindowEndsTheTakeAtOnceAndGetsNothing() {
        recordingWithSpeech()
        platformReset()
        editorLeaves()
        val other = Field()
        inputStartsOn(other, app = OTHER_APP, identity = OTHER_APP_FIELD)
        assertInterruptedAtOnce()
        assertEquals("no panel is asked for in the other app", 0, host.panelRequests)
        controller.inputViewStart()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertNothingHeldOrShownInTheOtherApp()
        assertEquals(emptyList<String>(), other.written)
        assertEquals(1, opened)
        assertEquals(0, host.panelRequests)
    }

    @Test fun repeatedRotationsKeepOneTakeWithAllItsSpeech() {
        recordingWithSpeech()
        rotateHidden()
        showPanel()
        input.say()
        await { frame().preview == "word word" }
        turn(); turn(); turn()
        editorLeaves()
        val last = Field()
        inputStartsOn(last)
        assertHeldForTheRotation()
        showPanel()
        input.say()
        await { frame().preview == "word word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word word"), last.written)
        assertEquals(1, input.starts.get())
        assertEquals(1, opened)
        assertEquals(1, historyRows().size)
    }

    @Test fun aLockDuringARotationHoldStopsAtOnceAndHoldsNothing() {
        recordingWithSpeech()
        rotateHidden()
        controller.screenOff()
        assertEquals("stopping", status())
        awaitInterruptedInHistory()
        assertNothingWritten()
        assertFalse("a lock never keeps the text", frame().held)
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertEquals(1, opened)
    }

    @Test fun losingTheMicrophoneDuringARotationHoldEndsTheTakeIntoHistory() {
        recordingWithSpeech()
        val next = rotateHidden()
        input.endUnexpectedly()
        awaitInterruptedInHistory()
        showPanel()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
        assertEquals(1, opened)
        assertEquals(1, input.starts.get())
    }

    @Test fun aCaptureSilencedDuringARotationHoldEndsTheTakeAtOnce() {
        recordingWithSpeech()
        controller.recordingConfigChanged { true }
        assertTrue("without a hold a silencing report changes nothing", controller.takeActive)
        assertEquals("recording", status())
        rotateHidden()
        assertHeldForTheRotation()
        controller.recordingConfigChanged { false }
        assertTrue(controller.takeActive)
        controller.recordingConfigChanged { true }
        assertEquals("no clock moved: at once, not at the gap", "stopping", status())
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    @Test fun aCaptureAlreadySilencedWhenTheHoldBeginsEndsTheTakeAtOnceAndAsksForNoPanel() {
        recordingWithSpeech()
        host.silenced = true
        turn()
        hidePanel()
        assertEquals("stopping", status())
        scheduler.drain()
        assertEquals(0, host.panelRequests)
        awaitInterruptedInHistory()
        assertNothingWritten()
    }

    private fun retargetedTo(identity: FieldIdentity, retention: EditorRetention): Field {
        recordingWithSpeech()
        platformReset()
        scheduler.advance(150)
        hidePanel()
        controller.inputFinish()
        val next = Field()
        live = next
        controller.inputStart(retention, FIELD_PACKAGE, identity)
        controller.inputViewStart()
        hidePanel()
        controller.windowHidden()
        scheduler.drain()
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        return next
    }

    private fun retargetedToNoEditor() = retargetedTo(NO_EDITOR_INPUT, EditorRetention.NO_EDITOR)

    private fun tapTheTakesField(): Field {
        hidePanel()
        controller.inputFinish()
        val back = Field()
        inputStartsOn(back)
        controller.inputViewStart()
        scheduler.advance(ROTATION_SETTLE_MS)
        return back
    }

    private fun stopAndAwaitHeld() {
        controller.microphonePressed()
        awaitTakeEnded()
        await { frame().held }
    }

    @Test fun anInputThatIsNoEditorAfterARotationIsNeverWrittenAndTheTextIsHeld() {
        val next = retargetedToNoEditor()
        stopAndAwaitHeld()
        assertEquals("nothing is written into a view that is no editor", emptyList<String>(), next.written)
        assertNothingWritten()
        assertTrue(historyRows().single().delivery != HistoryDelivery.ACCEPTED)
        assertHeld("unable_history")
        assertCopyHandsOverTheTextAndLeaves()
    }

    @Test fun anotherFieldOfTheSameAppAfterARotationIsNeverWrittenAndTheTextIsHeld() {
        val other = retargetedTo(OTHER_FIELD, EditorRetention.UNCLASSIFIABLE)
        stopAndAwaitHeld()
        assertEquals("never into a different field", emptyList<String>(), other.written)
        assertNothingWritten()
        assertTrue(historyRows().isEmpty())
        assertHeld("unable_unsaved")
        assertEquals(R.string.retention_field_off, frame().notice)
    }

    @Test fun aTakeWithoutAuthorityKeepsRecordingAndStopHoldsAllItsText() {
        retargetedToNoEditor()
        assertEquals("recording", status())
        assertEquals("no helper line: only the private-field line ever shows", null, frame().notice)
        assertEquals("not an interruption", 0, input.stops.get())
        input.say()
        await { frame().preview == "word word" }
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertTrue(controller.takeActive)
        stopAndAwaitHeld()
        assertEquals(null, frame().notice)
        assertHeld("unable_history", "word word")
    }

    @Test fun aTapOnTheTakesFieldAfterTheHoldSettledEndsTheTakeAndItsTextIsHeld() {
        retargetedToNoEditor()
        input.say()
        await { frame().preview == "word word" }
        val back = tapTheTakesField()
        awaitTakeEnded()
        await { frame().held }
        assertEquals(emptyList<String>(), back.written)
        assertNothingWritten()
        assertEquals("word word", frame().preview)
    }

    @Test fun theTakesFieldReturningDuringTheStopWaitAfterTheHoldSettledInsertsNothingAndTheTextIsHeld() {
        retargetedToNoEditor()
        holdDecode = true
        controller.microphonePressed()
        await { !MicrophoneOwner.state().occupied }
        val back = tapTheTakesField()
        runHeldDecodes()
        awaitTakeEnded()
        await { frame().held }
        assertEquals(emptyList<String>(), back.written)
        assertNothingWritten()
        assertEquals("word", frame().preview)
    }

    @Test fun theTakesFieldStartingInputAfterTheTextWasHeldInsertsNothing() {
        retargetedToNoEditor()
        stopAndAwaitHeld()
        val back = tapTheTakesField()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertEquals(emptyList<String>(), back.written)
        assertNothingWritten()
        assertHeld("unable_history")
        assertEquals(1, opened)
    }

    @Test fun aRestartOnTheTakesFieldAfterTheHoldSettledOnAMismatchGetsNoAuthorityAndStopHolds() {
        retargetedToNoEditor()
        val back = Field()
        inputStartsOn(back)
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        assertTrue("not an interruption", controller.takeActive)
        assertEquals("recording", status())
        stopAndAwaitHeld()
        assertEquals(emptyList<String>(), back.written)
        assertNothingWritten()
        assertHeld("unable_history")
    }

    @Test fun theTakesFieldStartingOnceItsInputFinishedAfterASettledMismatchEndsTheTakeAndTheTextIsHeld() {
        retargetedToNoEditor()
        controller.inputFinish()
        assertEquals("stopping", status())
        val back = Field()
        inputStartsOn(back)
        controller.inputViewStart()
        scheduler.advance(1000)
        awaitTakeEnded()
        await { frame().held }
        assertEquals(emptyList<String>(), back.written)
        assertNothingWritten()
        assertEquals(1, opened)
    }

    @Test fun stopThenARotationIntoAnotherFieldOfTheAppInsertsNothingAndTheTextIsHeld() {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        turn()
        editorLeaves()
        val other = Field()
        inputStartsOn(other, identity = OTHER_FIELD)
        showPanel()
        assertEquals("finishing", status())
        scheduler.advance(1000)
        runHeldDecodes()
        awaitTakeEnded()
        await { frame().held }
        assertEquals("never into a different field", emptyList<String>(), other.written)
        assertNothingWritten()
        assertHeld("unable_history")
    }

    @Test fun theTakeAfterOneThatLostItsAuthorityInsertsAgain() {
        val next = retargetedToNoEditor()
        stopAndAwaitHeld()
        controller.onDiscardAction()
        controller.microphonePressed()
        assertEquals(2, opened)
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word"), next.written)
        assertEquals(emptyList<String>(), field.written)
    }

    @Test fun aPlainHideWhileWithoutAuthorityInterruptsAtOnceAndAnotherAppGetsNothing() {
        retargetedToNoEditor()
        val requests = host.panelRequests
        hidePanel()
        assertEquals("stopping", status())
        controller.windowHidden()
        controller.inputFinish()
        val other = Field()
        inputStartsOn(other, app = OTHER_APP, identity = OTHER_APP_FIELD)
        assertEquals(requests, host.panelRequests)
        awaitTakeEnded()
        assertEquals(emptyList<String>(), other.written)
        assertNothingWritten()
    }

    @Test fun signalOrderATransientInputWithoutAnEditorInsideTheHoldKeepsAuthorityAndTheTakeEligible() {
        recordingWithSpeech()
        assertEquals(1, historyRows().size)
        val none = Field()
        var last = Field()
        repeat(2) {
            platformReset()
            scheduler.advance(130)
            hidePanel()
            controller.inputFinish()
            live = none
            controller.inputStart(EditorRetention.NO_EDITOR, null, NO_EDITOR_INPUT)
            controller.inputViewStart()
            hidePanel()
            controller.windowHidden()
            controller.inputFinish()
            last = Field()
            inputStartsOn(last)
            showPanel()
            assertEquals("the checkpoint is kept through the editor-less start", 1, historyRows().size)
            assertEquals("no editor is not a private editor", null, frame().notice)
            assertEquals("recording", status())
            scheduler.advance(ROTATION_SETTLE_MS)
            assertEquals(null, frame().notice)
        }
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word"), last.written)
        assertEquals(emptyList<String>(), none.written + field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals("word word", historyRows().single().text)
    }

    @Test fun aPrivateEditorTheTakeReboundToExcludesItFromHistoryAtOnceAndForGood() {
        recordingWithSpeech()
        assertEquals("checkpointed while the starting editor allowed it", 1, historyRows().size)
        val next = rotateHidden(EditorRetention.PASSWORD, OTHER_FIELD)
        assertTrue("excluded as soon as the private editor starts input", historyRows().isEmpty())
        showPanel()
        assertEquals(R.string.retention_field_off, frame().notice)
        input.say()
        await { frame().preview == "word word" }
        assertTrue(historyRows().isEmpty())
        stopAndAwaitHeld()
        assertEquals("never into a different field", emptyList<String>(), next.written)
        assertNothingWritten()
        assertTrue(historyRows().isEmpty())
        assertHeld("unable_unsaved", "word word")
    }

    private enum class HoldExit { GAP, SCREEN_OFF, MICROPHONE_LOSS, SILENCED, HIDE_IN_HOLD, HIDE_AFTER_PANEL }

    private fun aPrivateEditorInTheHoldKeepsNothing(exit: HoldExit, stopFirst: Boolean = false) {
        recordingWithSpeech()
        assertEquals(1, historyRows().size)
        if (stopFirst) {
            holdDecode = true
            controller.microphonePressed()
            await { !MicrophoneOwner.state().occupied }
        }
        val next = rotateHidden(EditorRetention.PASSWORD, OTHER_FIELD)
        assertTrue("excluded as soon as the private editor starts input", historyRows().isEmpty())
        when (exit) {
            HoldExit.GAP -> scheduler.advance(ROTATION_HOLD_GAP_MS)
            HoldExit.SCREEN_OFF -> controller.screenOff()
            HoldExit.MICROPHONE_LOSS -> input.endUnexpectedly()
            HoldExit.SILENCED -> controller.recordingConfigChanged { true }
            HoldExit.HIDE_IN_HOLD -> { hidePanel(); scheduler.advance(ROTATION_HOLD_GAP_MS) }
            HoldExit.HIDE_AFTER_PANEL -> {
                showPanel()
                scheduler.advance(ROTATION_SETTLE_MS)
                hidePanel()
                controller.windowHidden()
            }
        }
        runHeldDecodes()
        awaitTakeEnded()
        await { flushes.get() == 1 }
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertTrue(historyRows().isEmpty())
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
        assertFalse(controller.takeActive)
    }

    @Test fun aPrivateEditorInTheHoldThenTheGapKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.GAP)
    @Test fun aPrivateEditorInTheHoldThenALockKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.SCREEN_OFF)
    @Test fun aPrivateEditorInTheHoldThenTheMicrophoneLostKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.MICROPHONE_LOSS)
    @Test fun aPrivateEditorInTheHoldThenSilencingKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.SILENCED)
    @Test fun aPrivateEditorInTheHoldThenAHideInTheHoldKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.HIDE_IN_HOLD)
    @Test fun aPrivateEditorInTheHoldThenARealHideKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.HIDE_AFTER_PANEL)
    @Test fun aPrivateEditorInTheStopWaitsHoldThenTheGapKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.GAP, stopFirst = true)
    @Test fun aPrivateEditorInTheStopWaitsHoldThenALockKeepsNothing() = aPrivateEditorInTheHoldKeepsNothing(HoldExit.SCREEN_OFF, stopFirst = true)
    @Test fun aPrivateEditorInTheStopWaitsHoldThenAHideInTheHoldKeepsNothing() =
        aPrivateEditorInTheHoldKeepsNothing(HoldExit.HIDE_IN_HOLD, stopFirst = true)
    @Test fun aPrivateEditorInTheStopWaitsHoldThenARealHideKeepsNothing() =
        aPrivateEditorInTheHoldKeepsNothing(HoldExit.HIDE_AFTER_PANEL, stopFirst = true)

    @Test fun aNoLearningEditorInTheHoldExcludesTheTakeAlsoWithoutTheReturningPanel() {
        recordingWithSpeech()
        assertEquals(1, historyRows().size)
        rotateHidden(EditorRetention.NO_LEARNING, OTHER_FIELD)
        assertTrue(historyRows().isEmpty())
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        awaitTakeEnded()
        await { flushes.get() == 1 }
        scheduler.drain()
        assertTrue(historyRows().isEmpty())
    }

    @Test fun anUnclassifiableEditorExcludesTheTakeWhenThePanelSettledOnItAt1000MsAndNotAt999() {
        recordingWithSpeech()
        rotateHidden(EditorRetention.UNCLASSIFIABLE, OTHER_FIELD)
        assertEquals("not private by itself during the hold", 1, historyRows().size)
        showPanel()
        scheduler.advance(999)
        assertEquals(1, historyRows().size)
        assertEquals(null, frame().notice)
        scheduler.advance(1)
        assertTrue(historyRows().isEmpty())
        assertEquals(R.string.retention_field_off, frame().notice)
        assertTrue("the take goes on", controller.takeActive)
    }

    @Test fun aTakeStartedInAPrivateFieldStaysExcludedAfterARotationToAnOrdinaryField() {
        controller.inputStart(EditorRetention.PASSWORD, FIELD_PACKAGE, FIELD)
        controller.inputViewStart()
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        val next = rotateHidden(EditorRetention.ELIGIBLE, OTHER_FIELD)
        showPanel()
        assertEquals(R.string.retention_field_off, frame().notice)
        scheduler.advance(ROTATION_SETTLE_MS)
        assertEquals(R.string.retention_field_off, frame().notice)
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitHeld()
        assertEquals("a different field: held, never written", emptyList<String>(), next.written)
        assertTrue(historyRows().isEmpty())
        assertHeld("unable_unsaved", "word word")
    }

    private enum class StopWait { BEFORE_FINAL_DECODE, BEFORE_SAVE_ACK }

    private fun stoppedWaitingAt(boundary: StopWait) {
        recordingWithSpeech()
        if (boundary == StopWait.BEFORE_FINAL_DECODE) holdDecode = true else holdHistory = true
        controller.microphonePressed()
        await { !MicrophoneOwner.state().occupied }
        if (boundary == StopWait.BEFORE_SAVE_ACK) await { flushes.get() == 1 }
        assertEquals("finishing", status())
        assertEquals(emptyList<String>(), field.written)
    }

    private fun textPrepared() {
        runHeldDecodes()
        runHeldHistory()
        awaitTextPrepared()
    }

    private fun aRotationInTheStopWaitInsertsOnceIntoTheReturnedField(boundary: StopWait) {
        stoppedWaitingAt(boundary)
        platformReset()
        val next = recreatedEditorTakesInput()
        assertEquals(1, host.panelRequests)
        textPrepared()
        assertEquals("the result waits for the panel", emptyList<String>(), field.written + next.written)
        showPanel()
        assertEquals("finishing", status())
        assertFalse(frame().microphoneEnabled)
        scheduler.advance(999)
        scheduler.drain()
        assertEquals("and for the panel to settle: not at 999 ms", emptyList<String>(), field.written + next.written)
        scheduler.advance(1)
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(1, input.starts.get())
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
        assertEquals("no timer repeats it", listOf("word"), next.written)
        assertEquals(1, host.returns)
    }

    @Test fun aRotationBeforeTheFinalDecodeInsertsOnceIntoTheReturnedFieldAt1000MsAndNotAt999() =
        aRotationInTheStopWaitInsertsOnceIntoTheReturnedField(StopWait.BEFORE_FINAL_DECODE)

    @Test fun aRotationBeforeTheHistorySaveIsAcknowledgedInsertsOnceIntoTheReturnedField() =
        aRotationInTheStopWaitInsertsOnceIntoTheReturnedField(StopWait.BEFORE_SAVE_ACK)

    @Test fun aKeptEditorsRotationInTheStopWaitInsertsOnceWhenThePanelSettled() {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        platformReset()
        assertEquals("finishing", status())
        textPrepared()
        scheduler.advance(999)
        scheduler.drain()
        assertEquals(emptyList<String>(), field.written)
        scheduler.advance(1)
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), field.written)
        assertEquals(0, host.panelRequests)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
    }

    @Test fun stopOnThePlatformResetPanelInsertsOnceIntoTheRecreatedEditor() {
        recordingWithSpeech()
        platformReset()
        holdDecode = true
        controller.microphonePressed()
        await { !MicrophoneOwner.state().occupied }
        val next = recreatedEditorTakesInput()
        textPrepared()
        assertEquals(emptyList<String>(), field.written + next.written)
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), next.written)
        assertEquals(emptyList<String>(), field.written)
    }

    @Test fun aRotationAfterTheAcceptedInsertionNeitherUndoesNorRepeatsIt() {
        recordingWithSpeech()
        stopAndAwaitTheHandBack()
        editorLeaves()
        turn()
        controller.inputStart(EditorRetention.ELIGIBLE, FIELD_PACKAGE, FIELD)
        scheduler.advance(ROTATION_HOLD_GAP_MS * 2)
        assertEquals(listOf("word"), field.written)
        assertEquals(1, host.returns)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
        assertEquals(1, opened)
        assertEquals(0, host.panelRequests)
    }

    @Test fun aRotationInTheStopWaitWhosePanelNeverReturnsSavesToHistoryOnlyAt3000MsAndNotAt2999() {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        val next = rotateHidden()
        textPrepared()
        scheduler.advance(2999)
        assertTrue("the result is held for the panel", controller.takeActive)
        assertEquals("finishing", status())
        scheduler.advance(1)
        await { !controller.takeActive && historyRows().single().delivery == HistoryDelivery.NOT_ATTEMPTED }
        assertEquals("word", historyRows().single().text)
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
        assertEquals(1, opened)
    }

    @Test fun aRealHideInTheStopWaitAfterTheReturnedPanelSettledSendsTheResultToHistoryOnly() {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        val next = rotateHidden()
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        hidePanel()
        runHeldDecodes()
        awaitInterruptedInHistory()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
    }

    private fun rotateToARecreatedEditor(): Field {
        platformReset()
        return recreatedEditorTakesInput().also { showPanel() }
    }

    @Test fun aRecordingChoiceOpenThroughARotationIsShownAgainAndContinueKeepsTheTake() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        assertEquals(PanelChoice.RECORDING, frame().choice)
        val next = rotateToARecreatedEditor()
        assertEquals("the returned panel shows the same choice", PanelChoice.RECORDING, frame().choice)
        assertEquals("paused", status())
        assertFalse(frame().ringLive)
        scheduler.advance(ROTATION_SETTLE_MS)
        assertEquals("a rotation never chooses", PanelChoice.RECORDING, frame().choice)
        assertTrue(controller.takeActive)
        assertEquals("still paused: no second platform start", 1, input.starts.get())
        controller.onSafeAction()
        assertEquals(2, input.starts.get())
        assertEquals("recording", status())
        input.say()
        await { frame().preview == "word word" }
        stopAndAwaitTheHandBack()
        assertEquals(listOf("word word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(1, opened)
    }

    @Test fun stopAndInsertOnARecordingChoiceShownAgainAfterARotationInsertsOnceThere() {
        recordingWithSpeech()
        controller.cancelAndReturn()
        val next = rotateToARecreatedEditor()
        scheduler.advance(ROTATION_SETTLE_MS)
        controller.chooseStop()
        await { host.returns == 1 }
        awaitTakeEnded()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertEquals(listOf("word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
    }

    @Test fun discardOnARecordingChoiceShownAgainAfterARotationRemovesTheSavedText() {
        recordingWithSpeech()
        assertEquals(1, historyRows().size)
        controller.cancelAndReturn()
        val next = rotateToARecreatedEditor()
        assertEquals("a rotation never selects Discard", 1, historyRows().size)
        scheduler.advance(ROTATION_SETTLE_MS)
        assertEquals(1, historyRows().size)
        controller.onDiscardAction()
        awaitDiscardFinal()
        assertEquals(emptyList<String>(), next.written)
    }

    private fun finishingChoiceThroughARotation(preparedFirst: Boolean): Field {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        controller.cancelAndReturn()
        assertEquals(PanelChoice.FINISHING, frame().choice)
        if (preparedFirst) textPrepared()
        val next = rotateToARecreatedEditor()
        assertEquals(PanelChoice.FINISHING, frame().choice)
        assertEquals("finishing_choice", status())
        if (!preparedFirst) textPrepared()
        scheduler.advance(ROTATION_SETTLE_MS)
        scheduler.drain()
        assertEquals("a rotation never chooses", PanelChoice.FINISHING, frame().choice)
        assertEquals("the prepared text waits for the choice", emptyList<String>(), field.written + next.written)
        return next
    }

    private fun keepFinishingInsertsOnceInto(next: Field) {
        controller.onSafeAction()
        await { host.returns == 1 }
        awaitTakeEnded()
        assertEquals(listOf("word"), next.written)
        assertEquals(emptyList<String>(), field.written)
        assertEquals(HistoryDelivery.ACCEPTED, historyRows().single().delivery)
    }

    @Test fun aFinishingChoiceOpenThroughARotationHoldsTheTextPreparedUnderItUntilKept() =
        keepFinishingInsertsOnceInto(finishingChoiceThroughARotation(preparedFirst = false))

    @Test fun aFinishingChoiceOpenThroughARotationHoldsTheTextPreparedBeforeItUntilKept() =
        keepFinishingInsertsOnceInto(finishingChoiceThroughARotation(preparedFirst = true))

    @Test fun discardOnAFinishingChoiceShownAgainAfterARotationRemovesTheSavedText() {
        val next = finishingChoiceThroughARotation(preparedFirst = false)
        controller.onDiscardAction()
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        awaitDiscardFinal()
        assertEquals(emptyList<String>(), next.written)
    }

    @Test fun aLockDuringARotationOverridesAnOpenChoiceAndTheTakeGoesToHistory() {
        stoppedWaitingAt(StopWait.BEFORE_FINAL_DECODE)
        controller.cancelAndReturn()
        assertEquals(PanelChoice.FINISHING, frame().choice)
        val next = rotateHidden()
        controller.screenOff()
        runHeldDecodes()
        awaitInterruptedInHistory()
        showPanel()
        scheduler.advance(ROTATION_SETTLE_MS)
        assertEquals("no choice comes back after a lock", null, frame().choice)
        assertNothingWritten()
        assertEquals(emptyList<String>(), next.written)
    }

    @Test fun theRotationIsReadAtEachEditorEventAndAtTheTakesStartAndNowhereElse() {
        openPanel()
        assertEquals(3, rotations.observed)
        scheduler.drain()
        input.say()
        await { frame().preview == "word" }
        turn()
        controller.recordingConfigChanged { false }
        scheduler.advance(ROTATION_SETTLE_MS)
        controller.cancelAndReturn()
        controller.onSafeAction()
        assertEquals("the settle timer, the panel and the choice read nothing", 3, rotations.observed)
        turn()
        hidePanel()
        assertEquals(4, rotations.observed)
        scheduler.advance(ROTATION_HOLD_GAP_MS)
        assertEquals("the gap timer and the interruption read nothing", 4, rotations.observed)
        awaitTakeEnded()
    }

    @Test fun aRotationHoldCallsItsPortsInTableOrder() {
        var next = Field()
        val table = listOf<Triple<String, () -> Unit, List<String>>>(
            Triple("open and speak", { recordingWithSpeech() },
                listOf("status:opening", "status:idle", "status:opening", "status:recording")),
            Triple("the display turns, the editor leaves, a recreated one starts input", { next = rotateHidden() },
                listOf("request_panel")),
            Triple("one millisecond before the gap ends", { scheduler.advance(2999) },
                emptyList()),
            Triple("the panel returns", { showPanel() },
                emptyList()),
            Triple("it settles", { scheduler.advance(ROTATION_SETTLE_MS) },
                emptyList()),
            Triple("Stop", { controller.microphonePressed() },
                listOf("status:finishing")),
            Triple("text prepared", { await { host.returns == 1 }; awaitTakeEnded() },
                listOf("write:word", "return", "status:idle")),
        )
        table.forEach { (step, input, expected) ->
            effects.clear()
            input()
            assertEquals(step, expected, effects.toList())
        }
        assertEquals(listOf("word"), next.written)
    }

    private fun aLossClearsThePreviewAndTheNextPanelStartsNoCapture(loss: () -> Unit) {
        recordingWithSpeech()
        assertEquals("word", frame().preview)
        loss()
        assertEquals("the preview is cleared at once", "", frame().preview)
        outputs.single().preview("late words")
        assertEquals("a preview decoded after the loss is not shown", "", frame().preview)
        restartInput(EditorRetention.PASSWORD)
        controller.inputViewStart()
        assertEquals(1, input.starts.get())
        awaitTakeEnded()
        outputs.single().preview("later words")
        restartInput(EditorRetention.PASSWORD)
        controller.inputViewStart()
        scheduler.drain()
        assertFalse(frame().preview.contains("late"))
        assertEquals("the panel shown again started no capture", 1, input.starts.get())
        assertEquals(1, opened)
        assertNothingWritten()
    }

    @Test fun anInputRestartClearsThePreviewAndTheNextPanelStartsNoCapture() =
        aLossClearsThePreviewAndTheNextPanelStartsNoCapture { restartInput() }

    @Test fun aHideClearsThePreviewAndTheNextPanelStartsNoCapture() =
        aLossClearsThePreviewAndTheNextPanelStartsNoCapture { hidePanel() }

    @Test fun theInputsEndClearsThePreviewAndTheNextPanelStartsNoCapture() =
        aLossClearsThePreviewAndTheNextPanelStartsNoCapture { controller.inputFinish() }

    @Test fun destructionClearsThePreviewAndKeepsTheCaptureUntilItsReleaseIsAcknowledged() {
        val gate = CountDownLatch(1)
        input.releaseGate = gate
        recordingWithSpeech()
        destroy(controller)
        assertEquals("", frame().preview)
        outputs.single().preview("late words")
        assertEquals("", frame().preview)
        assertTrue("the capture is kept until its release is acknowledged", MicrophoneOwner.state().occupied)
        assertEquals(1, input.starts.get())
        gate.countDown()
        await { !MicrophoneOwner.state().occupied }
        assertFalse(controller.takeActive)
        assertEquals(1, input.starts.get())
        assertNothingWritten()
    }

    @Test fun eachTakeReadsTheRecordingSwitchAtItsStart() {
        recordings = true
        recordingWithSpeech()
        assertTrue(frame().banner)
        recordings = false
        controller.render()
        assertTrue("a take keeps the switch it started with", frame().banner)
        input.endUnexpectedly()
        awaitInterruptedInHistory()
        awaitOutcomeThenDiscardHeld()
        restartInput()
        controller.inputViewStart()
        controller.microphonePressed()
        assertTrue(controller.takeActive)
        assertEquals(2, opened)
        assertFalse("the next take started with the switch off", frame().banner)
        assertEquals(0, recordingSaves)
    }

    private companion object {
        const val FIELD_PACKAGE = "org.example.editor"
        val FIELD = FieldIdentity(FIELD_PACKAGE, 7, 1, 0, null, 0)
        val OTHER_FIELD = FieldIdentity(FIELD_PACKAGE, 8, 1, 0, null, 0)
        val NO_EDITOR_INPUT = FieldIdentity(FIELD_PACKAGE, 0, 0, 0, null, -1)
        const val OTHER_APP = "org.example.other"
        val OTHER_APP_FIELD = FieldIdentity(OTHER_APP, 3, 1, 0, null, 0)
        val STATUS = mapOf(
            R.string.status_opening to "opening", R.string.status_idle to "idle", R.string.status_recording to "recording",
            R.string.status_finishing to "finishing", R.string.status_failed to "failed",
            R.string.status_unable_insert to "unable_insert", R.string.status_unconfirmed to "unconfirmed",
            R.string.status_no_permission to "no_permission", R.string.status_stopping_recording to "stopping",
            R.string.status_unable_history to "unable_history", R.string.status_unable_unsaved to "unable_unsaved",
            R.string.status_release_failed to "release_failed", R.string.status_paused to "paused",
            R.string.status_finishing_choice to "finishing_choice", R.string.status_back_warning to "back_warning",
        ).withDefault { "status $it" }
    }
}
