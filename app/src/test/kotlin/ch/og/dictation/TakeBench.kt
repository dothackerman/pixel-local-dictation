package ch.og.dictation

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
import ch.og.dictation.take.awaitTake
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
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.robolectric.Robolectric
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ServiceController

/**
 * One scripted take through the real service on the host (#77): audio, the recognizer and the
 * editor are substituted, everything between is the app's. Each step is written to [lines] as
 * `> step`, followed by every frame a panel showed during it, so a script's lines are its
 * panel-frame sequence. Decoding, the microphone's release and the main thread run only when a
 * step runs them, so the sequence is the same on every run.
 */
class TakeBench(
    /** What the recognizer writes for a chunk of these samples. */
    recognize: (FloatArray) -> String = { if (it[0] > 0.4f) "second words" else "first words" },
    /** Each take records from the next microphone handed to [plug]; none left, the recorder cannot be made. Else all take [microphone]. */
    perTakeMicrophones: Boolean = false,
) : AutoCloseable {
    /** One editor field; [accepts] is what its write answers, [shows] whether the written text can be read back. */
    inner class Field(service: DictationImeService) : BaseInputConnection(View(service), false) {
        private val content = StringBuilder()
        /** Every text written to it. */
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
    /** Decoding runs only when the bench or the test drains it. */
    val decode = ManualExecutor()
    /** Chunks the segmenter was handed, and its flushes. */
    val accepted = AtomicInteger()
    val flushes = AtomicInteger()
    /** The microphone every take records from, unless each has its own; its release waits for [releaseMicrophone]. */
    val microphone = FakeMicrophone(releaseGate = CountDownLatch(1))
    private val plugged = LinkedBlockingQueue<FakeMicrophone>()
    private val microphones = ConcurrentLinkedQueue(listOf(microphone))
    val runtime: DictationRuntime
    /** This bench's Wiring: an engine around [runtime] and the fake recorder; restored by [close]. */
    val wiring: WiringOverride
    /** The build's History folder when the bench was made. */
    val historyRoot: File
    private val services = mutableListOf<ServiceController<DictationImeService>>()
    /** The field each service started on. */
    val firstField = mutableMapOf<DictationImeService, Field>()
    /** Writes that reached any field. */
    var commits = 0
        private set
    private var closed = false
    private var fed = 0

    /** What the editor's write answers. */
    var accepts = true
    /** The written text shows in the field; false: the editor answers the write and shows nothing (yet). */
    var shows = true
    /** Steps and the frames each one showed. */
    val lines = mutableListOf<String>()
    /** The panel shown now. */
    lateinit var panel: View
        private set
    private val service get() = services.last().get()

    init {
        shadowOf(app).grantPermissions(Manifest.permission.RECORD_AUDIO)
        runtime = syntheticRuntime(decode, passThroughSegments({ accepted.incrementAndGet() }, { flushes.incrementAndGet() }), recognize)
        val recorder = if (perTakeMicrophones) { { Recorder { plugged.remove() } } } else { { Recorder { microphone } } }
        wiring = app.overrideWiring { it.with(engine = Engine.prepared(runtime), recorderFactory = recorder) }
        historyRoot = app.wiring.storage.historyRoot
        HistoryIo.executor.submit { val store = HistoryIo.store(historyRoot); store.clear(store.clearableIds()) }.get(2, TimeUnit.SECONDS)
        HistoryNotice.entries.forEach { historyNotices(app).dismiss(it) }
        onPanelFrame = { frame, fresh -> lines += FrameText.line(frame, fresh, app.resources) }
    }

    /** The next takes record from [inputs], one each, in order. */
    fun plug(vararg inputs: FakeMicrophone) { inputs.forEach { plugged.add(it); microphones.add(it) } }

    /** History's rows now, in the folder the build's History had when the bench was made. */
    fun historyRows(): List<HistoryEntry> = HistoryIo.executor.submit<List<HistoryEntry>> { HistoryIo.store(historyRoot).list() }.get(2, TimeUnit.SECONDS)

    /** What History was handed so far is done, and the main thread saw its acknowledgements. */
    fun settleHistory() {
        pump()
        HistoryIo.executor.submit {}.get(2, TimeUnit.SECONDS)
        pump()
    }

    /** Puts [text] on the build's clipboard, as an earlier Copy did. */
    fun copy(text: String) = app.wiring.storage.clipboard.copy(text)

    /** What the build's clipboard holds: the service's Copy goes through Storage (ADR-029). */
    fun copied(): String? = lastCopy(app)

    /** Runs [action] as the named step. */
    fun step(name: String, action: TakeBench.() -> Unit) {
        lines += "> $name"
        action()
        pump()
        // What History acknowledged during the step belongs to it.
        HistoryIo.executor.submit {}.get(2, TimeUnit.SECONDS)
        pump()
    }

    fun editor(privateField: Boolean = false, pkg: String? = null) = EditorInfo().apply {
        packageName = pkg
        initialSelStart = 0; initialSelEnd = 0 // A real editor reports its selection; the default is -1.
        inputType = InputType.TYPE_CLASS_TEXT or
            if (privateField) InputType.TYPE_TEXT_VARIATION_PASSWORD else InputType.TYPE_TEXT_VARIATION_NORMAL
    }

    /** FUTO's microphone key: our service starts on [info] and shows its panel. */
    fun open(info: EditorInfo = editor()) { panel = service(info, warmUp = true).second }

    /** A new service starts on [info] and shows its panel; [warmUp] runs the decoding queued so far. */
    fun service(info: EditorInfo = editor(), warmUp: Boolean = accepted.get() == 0): Pair<DictationImeService, View> {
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

    /** Android destroys [service]. */
    fun destroy(service: DictationImeService) {
        val controller = services.single { it.get() === service }
        services.remove(controller)
        controller.destroy()
    }

    /** One chunk of speech reaches the recognizer and its text the panel. [second]: other words. */
    fun speak(second: Boolean = false) {
        val before = decode.submitted.get()
        fed++
        microphone.feed(if (second) 20000 else 1000)
        await { accepted.get() >= fed && decode.submitted.get() > before }
        decode.drain()
        pump()
    }

    /** One frame of [sample] reaches [input]; returns once the segmenter has had [count] chunks in all and decoding was handed one. */
    fun feed(input: FakeMicrophone, sample: Short, count: Int) {
        val before = decode.submitted.get()
        input.feed(sample)
        await { accepted.get() >= count && decode.submitted.get() > before }
    }

    fun press(id: Int) { panel.findViewById<View>(id).performClick(); pump() }

    fun systemBack() { service.onKeyDown(KeyEvent.KEYCODE_BACK, KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_BACK)); pump() }

    /** The microphone's release, which waits for this step, completes. */
    fun releaseMicrophone() {
        microphone.releaseGate!!.countDown()
        microphone.awaitReleaseCallbacks()
        pump()
    }

    /** The recognizer finishes and History acknowledges, until nothing is left to do. */
    fun finish() {
        repeat(3) {
            decode.drain()
            pump()
            HistoryIo.executor.submit {}.get(2, TimeUnit.SECONDS)
            pump()
        }
    }

    fun commits() = commits

    fun advance(ms: Long) { shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(ms)) }

    /** The display turns and Android recreates our panel inside the configuration change. */
    fun turn(rotation: Int) { panel = turn(service, rotation) }

    /** The display turns and [service]'s own configuration follows (Android's order); returns its recreated panel. */
    fun turn(service: DictationImeService, rotation: Int): View {
        val display = app.getSystemService(android.hardware.display.DisplayManager::class.java).getDisplay(android.view.Display.DEFAULT_DISPLAY)
        shadowOf(display).setRotation(rotation)
        return configure(service, if (rotation == Surface.ROTATION_90 || rotation == Surface.ROTATION_270) "+land" else "+port")
    }

    /** Changes [service]'s own configuration the way Android does when the method handles it; returns its recreated panel. */
    fun configure(service: DictationImeService, qualifiers: String): View {
        // Robolectric does not load the android.view.im meta-data, so hand the framework's own
        // configuration tracker what Android reads from method.xml (InputMethodInfo.getConfigChanges).
        val tracker = android.inputmethodservice.InputMethodService::class.java.getDeclaredField("mConfigTracker")
            .apply { isAccessible = true }.get(service)
        tracker.javaClass.getMethod("setHandledConfigChanges", Int::class.java).invoke(tracker, declaredConfigChanges())
        RuntimeEnvironment.setQualifiers(qualifiers)
        service.onConfigurationChanged(android.content.res.Configuration(service.resources.configuration))
        pump()
        return service.window.findViewById(R.id.panel)
    }

    /** The configuration changes method.xml declares the method handles itself. */
    fun declaredConfigChanges(): Int {
        val parser = app.resources.getXml(R.xml.method)
        while (parser.next() != org.xmlpull.v1.XmlPullParser.START_TAG || parser.name != "input-method") Unit
        return parser.getAttributeIntValue("http://schemas.android.com/apk/res/android", "configChanges", 0)
    }

    /** Pixel order (#56 trace): inside the turn Android restarts input on the kept editor and shows the recreated panel. */
    fun rotate(rotation: Int, info: EditorInfo = editor()) {
        turn(rotation)
        service.onStartInput(info, true)
        service.onStartInputView(info, false)
        service.onWindowShown()
        pump()
        panel = service.window.findViewById(R.id.panel)
    }

    /** The display turns, the editor restarts input and hides our panel; the panel does not come back. */
    fun rotateAndLoseThePanel(rotation: Int, info: EditorInfo = editor()) {
        turn(rotation)
        service.onStartInput(info, true)
        service.onFinishInputView(false)
        pump()
    }

    /** The user taps another field: its input starts and our panel is shown on it. */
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

    fun pump() { shadowOf(Looper.getMainLooper()).idle() }

    /** Waits until [condition] holds, running the main thread meanwhile, and runs it once more. */
    fun await(condition: () -> Boolean) {
        if (!condition()) awaitTake(seconds = 3, step = ::pump, condition = condition)
        pump()
    }

    /** Ends the take and puts the process back as it was; the recorded [lines] stay. */
    override fun close() {
        if (closed) return
        closed = true
        onPanelFrame = null
        try {
            microphones.forEach { it.releaseGate?.countDown() }
            services.asReversed().forEach { runCatching { it.destroy() } }
            owner.free(microphones, ::await)
            decode.drain()
            settleHistory() // The take ends when the capture's callback runs.
            runtime.close()
            decode.drain()
        } finally {
            wiring.close()
            owner.after()
        }
    }
}
