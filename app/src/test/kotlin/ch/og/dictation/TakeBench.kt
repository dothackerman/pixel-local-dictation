package ch.og.dictation

import ch.og.dictation.take.awaitHistoryThread
import ch.og.dictation.take.getOrHang
import ch.og.dictation.take.idleMain
import ch.og.dictation.audio.Recorder
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.historyNotices
import ch.og.dictation.panel.FrameText
import ch.og.dictation.panel.onPanelFrame
import ch.og.dictation.recognition.DictationRuntime
import ch.og.dictation.recognition.Engine
import ch.og.dictation.storage.lastCopy
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.take.FreeMicrophoneOwner
import ch.og.dictation.take.ManualExecutor
import ch.og.dictation.take.awaitUntil
import ch.og.dictation.take.passThroughSegments
import ch.og.dictation.take.syntheticRuntime
import ch.og.dictation.history.HistoryEntry
import android.Manifest
import android.content.Intent
import android.os.Binder
import android.os.Looper
import android.text.InputType
import android.view.KeyEvent
import android.view.Surface
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputBinding
import java.io.File
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertTrue
import org.robolectric.Robolectric
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ServiceController

class TakeBench(
    recognize: (FloatArray) -> String = { if (it[0] > 0.4f) "second words" else "first words" },
    perTakeMicrophones: Boolean = false,
) : AutoCloseable {
    inner class Field(service: DictationImeService) : BaseInputConnection(View(service), false) {
        private val content = StringBuilder()
        val inserted = mutableListOf<String>()
        override fun commitText(text: CharSequence?, newCursorPosition: Int): Boolean {
            commits++
            inserted.add(text.toString())
            val accepted = accepts
            if (accepted) content.append(text)
            return accepted
        }
        override fun getTextBeforeCursor(length: Int, flags: Int): CharSequence = if (shows) content.takeLast(length).toString() else ""
        override fun getExtractedText(request: android.view.inputmethod.ExtractedTextRequest?, flags: Int) = null
    }

    val app: android.app.Application = RuntimeEnvironment.getApplication()
    private val owner = FreeMicrophoneOwner().also { it.before() }
    val decode = ManualExecutor()
    val accepted = AtomicInteger()
    val flushes = AtomicInteger()
    val microphone = FakeMicrophone(releaseGate = CountDownLatch(1))
    private val plugged = LinkedBlockingQueue<FakeMicrophone>()
    private val microphones = ConcurrentLinkedQueue(listOf(microphone))
    val runtime: DictationRuntime
    val wiring: WiringOverride
    val historyRoot: File
    private val services = mutableListOf<ServiceController<DictationImeService>>()
    val firstField = mutableMapOf<DictationImeService, Field>()
    var commits = 0
        private set
    private var closed = false
    private var fed = 0

    var accepts = true
    var shows = true
    val lines = mutableListOf<String>()
    lateinit var panel: View
        private set
    private val service get() = services.last().get()

    init {
        shadowOf(app).grantPermissions(Manifest.permission.RECORD_AUDIO)
        runtime = syntheticRuntime(decode, passThroughSegments({ accepted.incrementAndGet() }, { flushes.incrementAndGet() }), recognize)
        val recorder = if (perTakeMicrophones) { { Recorder { plugged.remove() } } } else { { Recorder { microphone } } }
        wiring = app.overrideWiring { it.with(engine = Engine.prepared(runtime), recorderFactory = recorder) }
        historyRoot = app.wiring.storage.historyRoot
        HistoryIo.executor.submit { val store = HistoryIo.store(historyRoot); store.clear(store.clearableIds()) }.getOrHang("the History thread cleared the store")
        HistoryNotice.entries.forEach { historyNotices(app).dismiss(it) }
        onPanelFrame = { frame, fresh -> lines += FrameText.line(frame, fresh, app.resources) }
    }

    fun plug(vararg inputs: FakeMicrophone) { inputs.forEach { plugged.add(it); microphones.add(it) } }

    fun historyRows(): List<HistoryEntry> = HistoryIo.executor.submit<List<HistoryEntry>> { HistoryIo.store(historyRoot).list() }.getOrHang("the History thread listed the rows")

    fun settleHistory() {
        pump()
        awaitHistoryThread()
        pump()
    }

    fun copy(text: String) = app.wiring.storage.clipboard.copy(text)

    fun copied(): String? = lastCopy(app)

    fun step(name: String, action: TakeBench.() -> Unit) {
        lines += "> $name"
        action()
        pump()
        awaitHistoryThread()
        pump()
    }

    fun editor(privateField: Boolean = false, pkg: String? = null) = EditorInfo().apply {
        packageName = pkg
        initialSelStart = 0; initialSelEnd = 0
        inputType = InputType.TYPE_CLASS_TEXT or
            if (privateField) InputType.TYPE_TEXT_VARIATION_PASSWORD else InputType.TYPE_TEXT_VARIATION_NORMAL
    }

    fun open(info: EditorInfo? = editor()) { panel = service(info, warmUp = true).second }

    fun service(info: EditorInfo? = editor(), warmUp: Boolean = accepted.get() == 0): Pair<DictationImeService, View> {
        val created = Robolectric.buildService(DictationImeService::class.java).create()
        services.add(created)
        val service = created.get()
        val connection = Field(service)
        firstField[service] = connection
        val inputMethod = service.onCreateInputMethodInterface()
        inputMethod.bindInput(InputBinding(connection, Binder(), 1000, 1000))
        inputMethod.startInput(connection, info)
        val view = service.onCreateInputView()
        Robolectric.buildActivity(android.app.Activity::class.java).setup().get().setContentView(view)
        service.onStartInputView(info, false)
        if (warmUp) decode.drain()
        pump()
        return service to view
    }

    fun destroy(service: DictationImeService) {
        val controller = services.single { it.get() === service }
        services.remove(controller)
        controller.destroy()
    }

    fun speak(second: Boolean = false) {
        val before = decode.submitted.get()
        fed++
        microphone.feed(if (second) 20000 else 1000)
        await { accepted.get() >= fed && decode.submitted.get() > before }
        decode.drain()
        pump()
    }

    fun feed(input: FakeMicrophone, sample: Short, count: Int) {
        val before = decode.submitted.get()
        input.feed(sample)
        await { accepted.get() >= count && decode.submitted.get() > before }
    }

    fun press(id: Int) { panel.findViewById<View>(id).performClick(); pump() }

    fun systemBack() { service.onKeyDown(KeyEvent.KEYCODE_BACK, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_BACK)); pump() }

    fun releaseMicrophone() {
        microphone.releaseGate!!.countDown()
        settleCaptures()
        assertTrue("the microphone was not released", microphone.releases.get() > 0)
    }

    private fun settleCaptures() = owner.settleCaptures(microphones, ::pump)

    fun finish() {
        repeat(3) {
            settleCaptures()
            decode.drain()
            pump()
            awaitHistoryThread()
            pump()
        }
    }

    fun commits() = commits

    fun advance(ms: Long) { shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(ms)) }

    fun turn(rotation: Int) { panel = turn(service, rotation) }

    fun turn(service: DictationImeService, rotation: Int): View {
        val display = app.getSystemService(android.hardware.display.DisplayManager::class.java).getDisplay(android.view.Display.DEFAULT_DISPLAY)
        shadowOf(display).setRotation(rotation)
        return configure(service, if (rotation == Surface.ROTATION_90 || rotation == Surface.ROTATION_270) "+land" else "+port")
    }

    fun configure(service: DictationImeService, qualifiers: String): View {
        val tracker = android.inputmethodservice.InputMethodService::class.java.getDeclaredField("mConfigTracker")
            .apply { isAccessible = true }.get(service)
        tracker.javaClass.getMethod("setHandledConfigChanges", Int::class.java).invoke(tracker, declaredConfigChanges())
        RuntimeEnvironment.setQualifiers(qualifiers)
        service.onConfigurationChanged(android.content.res.Configuration(service.resources.configuration))
        pump()
        return service.window.findViewById(R.id.panel)
    }

    fun declaredConfigChanges(): Int {
        val parser = app.resources.getXml(R.xml.method)
        while (parser.next() != org.xmlpull.v1.XmlPullParser.START_TAG || parser.name != "input-method") Unit
        return parser.getAttributeIntValue("http://schemas.android.com/apk/res/android", "configChanges", 0)
    }

    fun rotate(rotation: Int, info: EditorInfo = editor()) {
        turn(rotation)
        service.onStartInput(info, true)
        service.onStartInputView(info, false)
        service.onWindowShown()
        pump()
        panel = service.window.findViewById(R.id.panel)
    }

    fun rotateAndLoseThePanel(rotation: Int, info: EditorInfo = editor()) {
        turn(rotation)
        service.onStartInput(info, true)
        service.onFinishInputView(false)
        pump()
    }

    fun leaveTheField(info: EditorInfo = editor()) {
        service.onFinishInputView(false)
        service.onCreateInputMethodInterface().startInput(Field(service), info)
        service.onStartInputView(info, false)
        service.onWindowShown()
        pump()
    }

    fun lock() {
        val intent = Intent(Intent.ACTION_SCREEN_OFF)
        shadowOf(app).getReceiversForIntent(intent).single().onReceive(app, intent)
        pump()
    }

    fun unlock(info: EditorInfo = editor()) {
        app.sendBroadcast(Intent(Intent.ACTION_USER_PRESENT))
        service.onStartInput(info, true)
        service.onStartInputView(info, true)
        pump()
    }

    fun pump() { idleMain() }

    fun await(what: String = "the take reached the awaited state", condition: () -> Boolean) {
        awaitUntil(what, ::settleCaptures, condition)
        pump()
    }

    override fun close() {
        if (closed) return
        closed = true
        onPanelFrame = null
        try {
            microphones.forEach { it.releaseGate?.countDown() }
            services.asReversed().forEach { runCatching { it.destroy() } }
            owner.free(microphones) { await("the microphone was free", it) }
            decode.drain()
            settleHistory()
            runtime.close()
            decode.drain()
        } finally {
            wiring.close()
            owner.after()
        }
    }
}
