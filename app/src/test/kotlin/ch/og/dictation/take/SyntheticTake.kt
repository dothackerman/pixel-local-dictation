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

/*
 * One rig for synthetic takes on the host: the platform microphone, a pass-through segmenter, a
 * runtime around a scripted recognizer, work that runs only when the test runs it, and the
 * process-global microphone owner put back after each test.
 */

/** Runs what it is handed only at [drain] or [one], in order; any thread may hand it work. */
class ManualExecutor : Executor {
    private val work = LinkedBlockingQueue<Runnable>()
    /** How much work was handed over so far, and how much of it waits. */
    val submitted = AtomicInteger()
    val waiting get() = work.size
    override fun execute(command: Runnable) { work.add(command); submitted.incrementAndGet() }
    /** Runs the oldest work; there must be some. */
    fun one() = work.remove().run()
    fun drain() { while (true) (work.poll() ?: return).run() }
}

/** Each chunk is the audio handed over; [onAccept] and [onFlush] count the calls. */
fun passThroughSegments(onAccept: () -> Unit = {}, onFlush: () -> Unit = {}): () -> Segmenter = {
    object : Segmenter {
        override fun accept(samples: FloatArray): List<Chunk> { onAccept(); return listOf(Chunk(samples, true)) }
        override fun flush(): List<Chunk> { onFlush(); return emptyList() }
        override fun reset() {}
    }
}

/** A runtime whose recognizer answers [recognize] for each chunk, decoding on [decode] (the caller's thread by default). */
fun syntheticRuntime(
    decode: Executor = Executor { it.run() },
    segments: () -> Segmenter = passThroughSegments(),
    recognize: (FloatArray) -> String,
) = DictationRuntime(Variant.HISTORICAL_INT8, decode, { Recognizer { recognize(it) } }, segments)

/** A take's capture without a recorder: the test feeds audio and acknowledges Stop ([drained]) and cancel ([released]) unless told to. */
class FakeCapture(private val acknowledgesStop: Boolean = false, private val acknowledgesCancel: Boolean = false) : TakeCapture {
    lateinit var feed: (FloatArray) -> Unit
    lateinit var drained: (Result<ByteArray>) -> Unit
    var cancelled = false
    var released: (() -> Unit)? = null
    override fun start(accept: (FloatArray) -> Unit) { feed = accept }
    override fun stop(done: (Result<ByteArray>) -> Unit) { if (acknowledgesStop) done(Result.success(byteArrayOf())) else drained = done }
    override fun cancel(done: () -> Unit) { cancelled = true; if (acknowledgesCancel) done() else released = done }
}

/**
 * The platform microphone: like the platform recorder it captures frames only while started, and a
 * restart starts empty. Each failure switch makes the platform fail at that point.
 */
class FakeMicrophone(
    private val startFails: Boolean = false,
    /** So many releases fail first: the platform does not confirm them. */
    @Volatile var failedReleases: Int = 0,
    /** The release waits for it: the microphone stays owned meanwhile. */
    @Volatile var releaseGate: CountDownLatch? = null,
    /** The read that ends the recording fails, as when the permission is lost. */
    private val readFails: Boolean = false,
) : Recorder.AudioInput {
    override val bufferSize = 8
    private val frames = LinkedBlockingQueue<ShortArray>()
    private val releasers = ConcurrentLinkedQueue<Thread>()
    /** The platform recording was started (by a take's start and by each resume) and stopped (by each pause and by Stop). */
    val starts = AtomicInteger()
    val stops = AtomicInteger()
    val releases = AtomicInteger()
    /** The platform cannot stop the recording: a pause fails. */
    @Volatile var stopFails = false
    /** The platform cannot start the recording again: a resume fails. */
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

    /** One frame of [sample], captured only while the recording runs. */
    fun feed(sample: Short) { if (running) frames.add(shortArrayOf(sample)) }
    /** One frame of speech, whether or not the recording runs. */
    fun say() { frames.add(shortArrayOf(1000)) }

    /** The platform ends the recording by itself; the recorder's read thread has ended when this returns. */
    fun endUnexpectedly() {
        frames.add(shortArrayOf())
        val thread = checkNotNull(reader) { "the recording was never read" }
        thread.join(2000)
        assertFalse("the recorder's read did not end", thread.isAlive)
    }

    /**
     * Waits until a release ran and every release thread returned: the capture posts the owner's
     * and the take's callbacks after the platform release, so they are posted when this returns.
     */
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

/**
 * Polls [condition] until it holds, for up to [seconds]: [step] runs first each time (the test's
 * own scheduler or looper), so what it ran is seen by the check.
 */
fun awaitTake(seconds: Long = 5, step: () -> Unit = {}, condition: () -> Boolean) {
    val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
    while (System.nanoTime() < deadline) { step(); if (condition()) return; Thread.sleep(2) }
    step()
    assertTrue("timed out waiting for the take", condition())
}

/**
 * The process-global [MicrophoneOwner] around one test: free and accepting an automatic start
 * when it begins, accepting it again when it ends. [free] ends what a test left behind.
 */
class FreeMicrophoneOwner : ExternalResource() {
    public override fun before() {
        assertFalse("an earlier test left the microphone owned", MicrophoneOwner.state().occupied)
        MicrophoneOwner.acceptExplicitStart()
    }

    public override fun after() { MicrophoneOwner.acceptExplicitStart() }

    /**
     * Opens every release gate of [microphones], retries an unconfirmed release until the owner is
     * free, then waits until each release posted its callbacks. The owner is free before the
     * capture's callback reaches the take (MicrophoneCapture), so a take may still be open until the
     * caller runs what was posted; only then may its runtime close.
     */
    fun free(microphones: Iterable<FakeMicrophone>, await: (() -> Boolean) -> Unit) {
        microphones.forEach { it.openGate() }
        await {
            if (MicrophoneOwner.state().releaseFailed) MicrophoneOwner.retryRelease()
            !MicrophoneOwner.state().occupied
        }
        microphones.forEach { it.joinReleases() }
    }
}
