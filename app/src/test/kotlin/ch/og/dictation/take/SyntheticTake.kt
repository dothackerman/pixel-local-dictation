package ch.og.dictation.take

import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.Recorder
import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.DictationRuntime
import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.Segmenter
import ch.og.dictation.recognition.Variant
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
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
    private val releasers = ConcurrentLinkedQueue<Thread>()
    val starts = AtomicInteger()
    val stops = AtomicInteger()
    val releases = AtomicInteger()
    @Volatile var stopFails = false
    @Volatile var restartFails = false
    @Volatile var running = false
        private set
    @Volatile private var reader: Thread? = null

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
        releasers.add(Thread.currentThread())
        releaseGate?.await()
        if (releases.incrementAndGet() <= failedReleases) error("synthetic release failure")
    }

    fun feed(sample: Short) { if (running) frames.add(shortArrayOf(sample)) }
    fun say() { frames.add(shortArrayOf(1000)) }

    fun endUnexpectedly() {
        frames.add(shortArrayOf())
        val thread = checkNotNull(reader) { "the recording was never read" }
        thread.join(2000)
        assertFalse("the recorder's read did not end", thread.isAlive)
    }

    fun awaitReleaseCallbacks() {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3)
        while (releasers.isEmpty() && System.nanoTime() < deadline) Thread.sleep(2)
        assertFalse("the microphone was not released", releasers.isEmpty())
        joinReleases()
    }

    internal fun joinReleases() {
        for (thread in releasers) if (thread !== Thread.currentThread()) {
            thread.join(TimeUnit.SECONDS.toMillis(3))
            assertFalse("capture worker did not finish releasing the microphone", thread.isAlive)
        }
    }

    internal fun openGate() { releaseGate?.countDown() }
}

fun awaitTake(seconds: Long = 5, step: () -> Unit = {}, condition: () -> Boolean) {
    val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
    while (System.nanoTime() < deadline) { step(); if (condition()) return; Thread.sleep(2) }
    step()
    assertTrue("timed out waiting for the take", condition())
}

class FreeMicrophoneOwner : ExternalResource() {
    public override fun before() {
        assertFalse("an earlier test left the microphone owned", MicrophoneOwner.state().occupied)
        MicrophoneOwner.acceptExplicitStart()
    }

    public override fun after() { MicrophoneOwner.acceptExplicitStart() }

    fun free(microphones: Iterable<FakeMicrophone>, await: (() -> Boolean) -> Unit) {
        microphones.forEach { it.openGate() }
        await {
            if (MicrophoneOwner.state().releaseFailed) MicrophoneOwner.retryRelease()
            !MicrophoneOwner.state().occupied
        }
        microphones.forEach { it.joinReleases() }
    }
}
