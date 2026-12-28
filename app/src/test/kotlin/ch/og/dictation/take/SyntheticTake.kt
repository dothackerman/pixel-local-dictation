package ch.og.dictation.take

import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.Recorder
import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.DictationRuntime
import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.Segmenter
import ch.og.dictation.recognition.Variant
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertFalse
import org.junit.rules.ExternalResource

class ManualExecutor : Executor {
    private val work = LinkedBlockingQueue<Runnable>()
    val submitted = AtomicInteger()
    val waiting get() = work.size
    override fun execute(command: Runnable) { work.add(command); submitted.incrementAndGet() }
    fun one() = work.remove().run()
    fun drain() { while (true) (work.poll() ?: return).run() }
}

fun passThroughSegments(onAccept: () -> Unit = {}, onFlush: () -> Unit = {}): () -> Segmenter = {
    object : Segmenter {
        override fun accept(samples: FloatArray): List<Chunk> { onAccept(); return listOf(Chunk(samples, true)) }
        override fun flush(): List<Chunk> { onFlush(); return emptyList() }
        override fun reset() {}
    }
}

fun syntheticRuntime(
    decode: Executor = Executor { it.run() },
    segments: () -> Segmenter = passThroughSegments(),
    recognize: (FloatArray) -> String,
) = DictationRuntime(Variant.HISTORICAL_INT8, decode, { Recognizer { recognize(it) } }, segments)

class FakeCapture(private val acknowledgesStop: Boolean = false, private val acknowledgesCancel: Boolean = false) : TakeCapture {
    lateinit var feed: (FloatArray) -> Unit
    lateinit var drained: (Result<ByteArray>) -> Unit
    var cancelled = false
    var released: (() -> Unit)? = null
    override fun start(accept: (FloatArray) -> Unit) { feed = accept }
    override fun stop(done: (Result<ByteArray>) -> Unit) { if (acknowledgesStop) done(Result.success(byteArrayOf())) else drained = done }
    override fun cancel(done: () -> Unit) { cancelled = true; if (acknowledgesCancel) done() else released = done }
}

class FakeMicrophone(
    private val startFails: Boolean = false,
    @Volatile var failedReleases: Int = 0,
    @Volatile var releaseGate: CountDownLatch? = null,
    private val readFails: Boolean = false,
) : Recorder.AudioInput {
    override val bufferSize = 8
    private val frames = LinkedBlockingQueue<ShortArray>()
    val starts = AtomicInteger()
    val stops = AtomicInteger()
    val releases = AtomicInteger()
    @Volatile var stopFails = false
    @Volatile var restartFails = false
    @Volatile var running = false
        private set
    @Volatile private var reader: Thread? = null
    @Volatile private var heldAtGate: Pair<Thread, CountDownLatch>? = null

    override fun start() {
        val n = starts.incrementAndGet()
        if (startFails) error("synthetic start failure")
        if (n > 1 && restartFails) error("synthetic restart failure")
        frames.clear()
        running = true
    }
    override fun read(buffer: ShortArray): Int {
        reader = Thread.currentThread()
        val frame = frames.take()
        if (frame.isEmpty() && readFails) throw SecurityException("synthetic permission loss")
        frame.copyInto(buffer)
        return if (frame.isEmpty()) -1 else frame.size
    }
    override fun stop() {
        stops.incrementAndGet()
        running = false
        frames.offer(shortArrayOf())
        if (stopFails) error("synthetic stop failure")
    }
    override fun release() {
        releaseGate?.let { gate ->
            heldAtGate = Thread.currentThread() to gate
            gate.await()
        }
        if (releases.incrementAndGet() <= failedReleases) error("synthetic release failure")
    }

    fun feed(sample: Short) { if (running) frames.add(shortArrayOf(sample)) }
    fun say() { frames.add(shortArrayOf(1000)) }

    fun endUnexpectedly() {
        frames.add(shortArrayOf())
        val thread = checkNotNull(reader) { "the recording was never read" }
        thread.joinOrHang("the recorder's read ended")
    }

    internal fun holds(thread: Thread) =
        heldAtGate?.let { (held, gate) -> held === thread && gate.count > 0 } == true

    internal fun openGate() { releaseGate?.countDown() }
}

fun slowCaptureReports(): AutoCloseable {
    val testThread = Thread.currentThread()
    val slow: (MicrophoneState) -> Unit = { if (!it.occupied && Thread.currentThread() !== testThread) Thread.sleep(300) }
    MicrophoneOwner.observe(slow)
    return AutoCloseable { MicrophoneOwner.remove(slow) }
}

private fun captureThreads() = Thread.getAllStackTraces().keys.filter { it.name.startsWith("capture-") }

class FreeMicrophoneOwner : ExternalResource() {
    private var earlierCaptures = emptyList<Thread>()
    private val captureReports = AtomicInteger()
    private var countReport: (MicrophoneState) -> Unit = {}

    public override fun before() {
        assertFalse("an earlier test left the microphone owned", MicrophoneOwner.state().occupied)
        earlierCaptures = captureThreads()
        val testThread = Thread.currentThread()
        countReport = { if (Thread.currentThread() !== testThread) captureReports.incrementAndGet() }
        MicrophoneOwner.observe(countReport)
        MicrophoneOwner.acceptExplicitStart()
    }

    public override fun after() {
        MicrophoneOwner.remove(countReport)
        MicrophoneOwner.acceptExplicitStart()
    }

    fun settleCaptures(microphones: Iterable<FakeMicrophone>, deliver: () -> Unit = {}) {
        fun held(thread: Thread) = microphones.any { it.holds(thread) }
        fun running() = captureThreads().filter { it !in earlierCaptures && !held(it) }
        val guard = HangGuard("the capture threads finished and reported")
        while (true) {
            guard.check()
            val reportsBefore = captureReports.get()
            val running = running()
            deliver()
            val started = running()
            if (running.isEmpty() && started.isEmpty() && captureReports.get() == reportsBefore) return
            for (thread in running + started) while (thread.isAlive && !held(thread)) { thread.join(1); guard.check() }
        }
    }

    fun free(microphones: Iterable<FakeMicrophone>, await: (() -> Boolean) -> Unit) {
        microphones.forEach { it.openGate() }
        await {
            if (MicrophoneOwner.state().releaseFailed) MicrophoneOwner.retryRelease()
            !MicrophoneOwner.state().occupied
        }
        settleCaptures(microphones)
    }
}
