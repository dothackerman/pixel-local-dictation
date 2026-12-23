package ch.og.dictation

import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.diagnostics.BenchmarkStore
import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.diagnostics.LogFact
import ch.og.dictation.diagnostics.LogKey
import ch.og.dictation.diagnostics.OpaqueId
import ch.og.dictation.diagnostics.PanelGeometry
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.diagnostics.RotationTrace
import ch.og.dictation.diagnostics.StartupTrace
import ch.og.dictation.diagnostics.TraceDiagnostics
import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.historyNotices
import ch.og.dictation.ime.PermissionActivity
import ch.og.dictation.ime.editorPort
import ch.og.dictation.ime.fieldIdentityOf
import ch.og.dictation.ime.retentionOf
import ch.og.dictation.panel.PanelFrame
import ch.og.dictation.panel.renderPanel
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.take.EditorEvent
import ch.og.dictation.take.EditorRetention
import ch.og.dictation.take.RotationCounter
import ch.og.dictation.take.TakeController
import ch.og.dictation.take.TakeHost
import ch.og.dictation.take.TakeLog
import ch.og.dictation.take.TakeOpener
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.TakeScheduler
import ch.og.dictation.takerecord.TakeRecordStore
import ch.og.dictation.takerecord.TakeRecords
import android.Manifest
import android.view.KeyEvent
import android.view.Display
import android.hardware.display.DisplayManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.res.Configuration
import java.io.File
import java.time.Clock
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.inputmethodservice.InputMethodService
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.ContextThemeWrapper
import android.view.LayoutInflater
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.ImageButton
import java.util.concurrent.Executor

class DictationImeService : InputMethodService() {
    companion object {
        internal const val CONFIRM_DELAY_MS = TakeController.CONFIRM_DELAY_MS
    }
    private var shownFrame: PanelFrame? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private var rotationView = 0L
    private var displayRotation: Int? = null
    private var rotationChanges = 0L
    private var configurationOrientation: Int? = null
    private var rotationsAtConfiguration = 0L
    private val recordingCallback = object : android.media.AudioManager.AudioRecordingCallback() {
        override fun onRecordingConfigChanged(configs: MutableList<android.media.AudioRecordingConfiguration>?) {
            controller.recordingConfigChanged { configs.orEmpty().any { it.isClientSilenced } }
        }
    }
    private var startup: StartupTrace? = null
    private var panel: View? = null
    private var panelConfiguration: Configuration? = null
    private var geometryTake: OpaqueId? = null
    private var geometryUntilNs = 0L
    private var geometryRows = 0
    private val lastGeometry = mutableMapOf<TracePhase, PanelGeometry>()
    private var contentTopInsets: Int? = null
    private var visibleTopInsets: Int? = null
    private var touchableInsets: Int? = null

    private val host = object : TakeHost {
        override fun show(frame: PanelFrame, feedback: RecordingFeedback?) {
            val view = panel ?: return
            shownFrame = renderPanel(view, frame, shownFrame, feedback)
        }
        override fun returnToKeyboard(): Boolean {
            val switched = switchToPreviousInputMethod()
            if (!switched) {
                Diagnostics.log(LogEvent.NO_PREVIOUS_IME); requestHideSelf(0)
            }
            return switched
        }
        override fun requestPanel() { requestShowSelf(0) }
        override fun copy(text: String) { wiring.storage.clipboard.copy(text) }
        override fun askPermission() {
            startActivity(Intent(this@DictationImeService, PermissionActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        override fun historyNotice(notice: HistoryNotice) { historyNotices(this@DictationImeService).record(notice) }
        override fun hasMicPermission() =
            checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        override fun captureSilenced() = runCatching {
            getSystemService(android.media.AudioManager::class.java)?.activeRecordingConfigurations.orEmpty().any { it.isClientSilenced }
        }.getOrDefault(false)
        override fun currentField() = fieldIdentityOf(currentInputEditorInfo)
    }

    private val scheduler = object : TakeScheduler {
        override fun post(action: Runnable) { mainHandler.post(action) }
        override fun postDelayed(delayMs: Long, action: Runnable): TakeScheduler.Cancellable {
            mainHandler.postDelayed(action, delayMs)
            return TakeScheduler.Cancellable { mainHandler.removeCallbacks(action) }
        }
        override val executor = Executor { mainHandler.post(it) }
        override fun checkThread(what: String) { check(Looper.myLooper() == Looper.getMainLooper()) { "$what off the main thread" } }
    }

    private val opener = TakeOpener { start ->
        val wiring = this.wiring
        val historyRoot = wiring.storage.historyRoot
        openTake(start, wiring.recorderFactory(), wiring.engine, { HistoryIo.store(historyRoot) }, HistoryIo.executor)
    }

    private val rotations = object : RotationCounter {
        override fun observe() = observeRotation()
        override val changes: Long get() = rotationChanges
        override val view: Long? get() = rotationView.takeIf { it > 0 }
    }

    private val diagnostics = TraceDiagnostics(object : TraceDiagnostics.Lab {
        override val startup: StartupTrace? get() = this@DictationImeService.startup
        override fun beginStartupTake() = this@DictationImeService.startup?.beginTake(wiring.engine.modelReadyNs != null)
        override fun observeGeometry(take: OpaqueId?) { this@DictationImeService.observeGeometry(take) }
        override fun recordingEnabled() =
            BenchmarkStore.recordingEnabled(BenchmarkStore.isEnabled(this@DictationImeService), wiring.engine.liveReceipt() != null)
        override fun saveRecording(pcm: ByteArray, result: TakeResult, recognizer: String?) { saveBenchmarkTake(pcm, result, recognizer) }
    })

    private val log = object : TakeLog {
        override fun record(event: LogEvent, failure: Throwable?) { Diagnostics.log(event, failure = failure) }
    }

    private val records = TakeRecords { record ->
        val root = wiring.storage.takeRecordsRoot
        HistoryIo.executor.execute {
            try {
                TakeRecordStore(root, Clock.systemDefaultZone()).keep(record)
            } catch (e: Exception) {
                Diagnostics.log(LogEvent.TAKE_RECORD_WRITE_FAILED, failure = e)
            }
        }
    }

    private val controller = TakeController(host, scheduler, opener, editorPort { currentInputConnection }, diagnostics, rotations, MicrophoneOwner, log, records)

    private val screenOff = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            rotationEvent(RotationEvent.SCREEN_OFF)
            controller.screenOff()
        }
    }

    override fun onCreate() {
        val tracing = resources.getBoolean(R.bool.benchmark_receipts)
        val createdNs = if (tracing) System.nanoTime() else 0L
        val createdUptimeMs = if (tracing) SystemClock.uptimeMillis() else 0L
        super.onCreate()
        val superReturnedNs = if (tracing) System.nanoTime() else 0L
        val superReturnedUptimeMs = if (tracing) SystemClock.uptimeMillis() else 0L
        if (tracing) {
            if (RotationTrace.probeActive()) {
                lastConfiguration = Configuration(resources.configuration)
                attachProbeTrace(RotationEvent.SERVICE_CREATE)
            }
            startup = StartupTrace(wiring.storage.labFolder).also {
                it.event(TracePhase.SERVICE_CREATE, ns = createdNs, uptimeMs = createdUptimeMs)
                it.event(TracePhase.SERVICE_CREATE_SUPER_RETURNED, ns = superReturnedNs, uptimeMs = superReturnedUptimeMs)
            }
            observeGeometry()
        }
        listenToDisplay()
        observeRotation()
        configurationOrientation = resources.configuration.orientation
        getSystemService(android.media.AudioManager::class.java)?.registerAudioRecordingCallback(recordingCallback, mainHandler)
        registerReceiver(screenOff, IntentFilter(Intent.ACTION_SCREEN_OFF), Context.RECEIVER_NOT_EXPORTED)
        MicrophoneOwner.observe(controller.microphoneOwnerListener)
        val engine = wiring.engine
        val ready = engine.warmUp()
        startup?.event(TracePhase.WARM_UP_RETURNED)
        startup?.let { trace ->
            ready.whenComplete { _, failure ->
                trace.event(if (failure == null) TracePhase.MODEL_READY else TracePhase.MODEL_FAILED,
                    ns = engine.modelReadyNs ?: System.nanoTime())
            }
        }
        startup?.event(TracePhase.SERVICE_CREATE_END)
    }

    override fun onCreateInputView(): View {
        rotationView++
        controller.panelCreated()
        rotationEvent(RotationEvent.VIEW_CREATE)
        startup?.event(TracePhase.INPUT_VIEW_CREATE_BEGIN)
        val v = LayoutInflater.from(ContextThemeWrapper(this, R.style.Theme_Dictation)).inflate(R.layout.ime, null)
        startup?.event(TracePhase.INPUT_VIEW_INFLATED)
        panel = v
        panelConfiguration = Configuration(resources.configuration)
        observeGeometry(controller.startupTake)
        if (resources.getBoolean(R.bool.benchmark_receipts)) {
            var drawn = false
            v.viewTreeObserver.addOnDrawListener {
                if (!drawn && diagnostics.tracing) {
                    drawn = true
                    mainHandler.post { rotationEvent(RotationEvent.PANEL_DRAWN) }
                }
            }
        }
        if (startup != null) {
            v.viewTreeObserver.addOnPreDrawListener {
                recordGeometry(TracePhase.PRE_DRAW)
                true
            }
            var drawnTake: OpaqueId? = null
            v.viewTreeObserver.addOnDrawListener {
                val id = controller.startupTake
                if (id != null && id != drawnTake) {
                    drawnTake = id
                    startup?.event(TracePhase.PANEL_DRAW, id)
                }
            }
        }
        shownFrame = null
        v.findViewById<ImageButton>(R.id.microphone).setOnClickListener { controller.microphonePressed() }
        v.findViewById<ImageButton>(R.id.back).setOnClickListener { controller.cancelAndReturn() }
        v.findViewById<View>(R.id.choice_safe).setOnClickListener { controller.onSafeAction() }
        v.findViewById<View>(R.id.choice_stop).setOnClickListener { controller.chooseStop() }
        v.findViewById<View>(R.id.choice_discard).setOnClickListener { controller.onDiscardAction() }
        controller.render()
        startup?.event(TracePhase.INPUT_VIEW_CREATE_END)
        return v
    }

    override fun onStartInput(attribute: EditorInfo?, restarting: Boolean) {
        attachRotationTrace()
        rotationEvent(RotationEvent.INPUT_START, restarting)
        super.onStartInput(attribute, restarting)
        observeGeometry()
        Diagnostics.log(LogEvent.INPUT_START,
            LogFact(LogKey.RESTARTING, restarting), LogFact(LogKey.TAKE_ACTIVE, controller.takeActive))
        val editorRetention = retentionOf(attribute)
        controller.inputStart(editorRetention, attribute?.packageName, fieldIdentityOf(attribute))
        rotationEvent(RotationEvent.INPUT_START_DONE, restarting, retention = editorRetention)
    }

    private fun attachRotationTrace() {
        if (diagnostics.attachable && resources.getBoolean(R.bool.benchmark_receipts) &&
            RotationTrace.probeActive()) attachProbeTrace(RotationEvent.SERVICE_ATTACH)
    }

    private fun attachProbeTrace(event: RotationEvent) {
        diagnostics.attach(RotationTrace(File(wiring.storage.labFolder, "rotation-probe.jsonl")))
        rotationEvent(event)
        listenToDisplay()
    }

    override fun onStartInputView(info: EditorInfo?, restarting: Boolean) {
        attachRotationTrace()
        rotationEvent(RotationEvent.INPUT_VIEW_START, restarting)
        super.onStartInputView(info, restarting)
        controller.inputViewStart()
        rotationEvent(RotationEvent.INPUT_VIEW_START_DONE, restarting)
    }

    override fun onComputeInsets(outInsets: Insets) {
        super.onComputeInsets(outInsets)
        if (startup != null) {
            contentTopInsets = outInsets.contentTopInsets
            visibleTopInsets = outInsets.visibleTopInsets
            touchableInsets = outInsets.touchableInsets
            recordGeometry(TracePhase.COMPUTE_INSETS)
        }
    }

    private fun observeGeometry(takeId: OpaqueId? = null) {
        if (startup == null) return
        geometryTake = takeId
        geometryUntilNs = System.nanoTime() + 2_000_000_000L
        geometryRows = 0
        lastGeometry.clear()
        contentTopInsets = null
        visibleTopInsets = null
        touchableInsets = null
    }

    private fun recordGeometry(phase: TracePhase) {
        val trace = startup ?: return
        val id = geometryTake
        val ns = System.nanoTime()
        if (ns > geometryUntilNs || geometryRows >= 256) return
        val view = panel
        val decor = window?.window?.decorView ?: return
        val inWindow = IntArray(2)
        val onScreen = IntArray(2)
        val decorOnScreen = IntArray(2)
        view?.getLocationInWindow(inWindow)
        view?.getLocationOnScreen(onScreen)
        decor.getLocationOnScreen(decorOnScreen)
        val geometry = PanelGeometry(
            decorHeightPx = decor.height,
            decorTopScreenPx = decorOnScreen[1],
            panelMeasuredHeightPx = view?.measuredHeight,
            panelHeightPx = view?.height,
            panelWidthPx = view?.width,
            panelTopWindowPx = view?.let { inWindow[1] },
            panelTopScreenPx = view?.let { onScreen[1] },
            bannerVisible = view != null && shownFrame?.banner == true,
            contentTopInsetsPx = contentTopInsets,
            visibleTopInsetsPx = visibleTopInsets,
            touchableInsets = touchableInsets,
        )
        if (lastGeometry[phase] == geometry) return
        lastGeometry[phase] = geometry
        geometryRows++
        trace.geometry(phase, id, ns, geometry)
    }

    override fun onFinishInputView(finishingInput: Boolean) {
        rotationEvent(RotationEvent.INPUT_VIEW_FINISH, finishingInput)
        geometryTake = null
        geometryUntilNs = 0L
        controller.inputViewHidden()
        Diagnostics.log(LogEvent.INPUT_VIEW_FINISHED,
            LogFact(LogKey.FINISHING_INPUT, finishingInput), LogFact(LogKey.TAKE_ACTIVE, controller.takeActive))
        controller.editorEvent(EditorEvent.INPUT_VIEW_FINISH)
        super.onFinishInputView(finishingInput)
        rotationEvent(RotationEvent.INPUT_VIEW_FINISH_DONE, finishingInput)
    }

    override fun onFinishInput() {
        rotationEvent(RotationEvent.INPUT_FINISH)
        geometryTake = null
        geometryUntilNs = 0L
        controller.inputFinish()
        super.onFinishInput()
        rotationEvent(RotationEvent.INPUT_FINISH_DONE)
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        observeRotation()
        if (rotationChanges == rotationsAtConfiguration && configurationOrientation != null &&
            configurationOrientation != newConfig.orientation) rotationChanges++
        configurationOrientation = newConfig.orientation
        rotationsAtConfiguration = rotationChanges
        if (diagnostics.tracing) {
            val diff = lastConfiguration?.diff(newConfig)
            val handled = runCatching {
                getSystemService(InputMethodManager::class.java)?.inputMethodList
                    ?.firstOrNull { it.packageName == packageName }?.configChanges
            }.getOrNull()
            rotationEvent(RotationEvent.CONFIGURATION, configDiff = diff, handledConfig = handled)
        }
        lastConfiguration = Configuration(newConfig)
        super.onConfigurationChanged(newConfig)
        val layoutChanged = panelConfiguration?.let {
            it.orientation != newConfig.orientation || it.screenWidthDp != newConfig.screenWidthDp ||
                it.screenHeightDp != newConfig.screenHeightDp
        } ?: false
        if (layoutChanged && panel != null) setInputView(onCreateInputView())
        controller.settleAfterRotation()
        rotationEvent(RotationEvent.CONFIGURATION_DONE)
    }

    override fun onEvaluateFullscreenMode(): Boolean = false

    override fun onWindowShown() {
        rotationEvent(RotationEvent.WINDOW_SHOWN)
        super.onWindowShown()
    }

    override fun onWindowHidden() {
        rotationEvent(RotationEvent.WINDOW_HIDDEN)
        controller.windowHidden()
        super.onWindowHidden()
    }

    private fun rotationEvent(event: RotationEvent, flag: Boolean? = null, configDiff: Int? = null, handledConfig: Int? = null,
                              retention: EditorRetention? = null) =
        controller.rotationEvent(event, flag, configDiff, handledConfig, retention)

    private var lastConfiguration: Configuration? = null

    private fun observeRotation(): Int? {
        val current = runCatching {
            getSystemService(DisplayManager::class.java)?.getDisplay(Display.DEFAULT_DISPLAY)?.rotation
        }.getOrNull() ?: return displayRotation
        val last = displayRotation
        if (last != null && last != current) rotationChanges++
        displayRotation = current
        return current
    }

    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayChanged(displayId: Int) {
            if (displayId != Display.DEFAULT_DISPLAY) return
            observeRotation()
            controller.settleAfterRotation()
            rotationEvent(RotationEvent.DISPLAY_CHANGED)
        }
        override fun onDisplayAdded(displayId: Int) {}
        override fun onDisplayRemoved(displayId: Int) {}
    }
    private var displayListening = false

    private fun listenToDisplay() {
        if (displayListening) return
        displayListening = true
        getSystemService(DisplayManager::class.java)?.registerDisplayListener(displayListener, mainHandler)
    }

    override fun onDestroy() {
        rotationEvent(RotationEvent.SERVICE_DESTROY)
        if (displayListening) getSystemService(DisplayManager::class.java)?.unregisterDisplayListener(displayListener)
        controller.beginDestroy()
        getSystemService(android.media.AudioManager::class.java)?.unregisterAudioRecordingCallback(recordingCallback)
        MicrophoneOwner.remove(controller.microphoneOwnerListener)
        unregisterReceiver(screenOff)
        controller.finishDestroy()
        super.onDestroy()
    }

    private fun saveBenchmarkTake(pcm: ByteArray, result: TakeResult, recognizer: String?) {
        try {
            val json = BenchmarkStore.receipt(packageManager.getPackageInfo(packageName, 0).versionName, pcm, result, recognizer)
            val name = BenchmarkStore.of(this).saveIfEligible(true, result, pcm, SAMPLE_RATE, json)
            if (name != null) Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVED)
        } catch (e: Exception) {
            Diagnostics.log(LogEvent.COLLECTED_TAKE_SAVE_FAILED, failure = e)
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK && controller.backKey()) return true
        return super.onKeyDown(keyCode, event)
    }
}
