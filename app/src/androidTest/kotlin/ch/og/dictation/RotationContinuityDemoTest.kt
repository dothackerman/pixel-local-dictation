package ch.og.dictation

import ch.og.dictation.diagnostics.LabReceipts
import ch.og.dictation.history.HistoryEntry
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.audio.Recorder
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.diagnostics.RotationTrace
import ch.og.dictation.probe.SelfRotationProbeActivity
import ch.og.dictation.probe.SyntheticFixtureAudio
import ch.og.dictation.recognition.SAMPLE_RATE
import ch.og.dictation.take.ROTATION_HOLD_GAP_MS
import android.app.Instrumentation
import android.content.Intent
import android.os.Bundle
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class RotationContinuityDemoTest {
    private val instrumentation: Instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val traceFile = File(context.wiring.storage.labFolder, "rotation-probe.jsonl")

    @Test fun recreatedHiddenEditorGetsPanelBackAndStopInsertsOnce() = demo("demo52-hidden")

    private fun status(text: String) = instrumentation.sendStatus(0, Bundle().apply { putString("stream", text + "\n") })

    private val keys = KeyboardHandoff(instrumentation, ::status)

    private fun until(timeoutMs: Long, what: String, condition: () -> Boolean) {
        if (!keys.waitFor(timeoutMs, condition)) throw AssertionError("timed out: $what")
    }

    private fun currentIme(): String? = keys.currentIme()
    private fun ours(id: Int): AccessibilityNodeInfo? = keys.ourNode(id)

    private fun history(): List<HistoryEntry> = HistoryIo.executor.submit<List<HistoryEntry>> {
        HistoryIo.store(context.wiring.storage.historyRoot).list()
    }.get(2, TimeUnit.SECONDS)
    private fun statusText(): String = ours(R.id.status)?.text?.toString().orEmpty()

    private fun rows(run: String): List<JSONObject> =
        LabReceipts.lines(traceFile).map { JSONObject(it) }.filter { it.optString("run") == run }
    private fun count(run: String, event: String) = rows(run).count { it.getString("event") == event }

    private fun activity(): SelfRotationProbeActivity = SelfRotationProbeActivity.current ?: error("probe editor gone")

    private class FixtureInput(private val audio: FloatArray, val starts: AtomicInteger) : Recorder.AudioInput {
        override val bufferSize = 1280
        private val stopped = AtomicBoolean(false)
        private var offset = 0
        private var startedNs = 0L
        override fun start() { starts.incrementAndGet(); startedNs = System.nanoTime() }
        override fun read(buffer: ShortArray): Int {
            if (stopped.get()) return -1
            val due = startedNs + (offset + buffer.size) * 1_000_000_000L / SAMPLE_RATE
            val waitMs = (due - System.nanoTime()) / 1_000_000L
            if (waitMs > 0) SystemClock.sleep(waitMs)
            if (stopped.get()) return -1
            for (i in buffer.indices) {
                val at = offset + i
                buffer[i] = if (at < audio.size) (audio[at] * 32767f).toInt().coerceIn(-32768, 32767).toShort() else 0
            }
            offset += buffer.size
            return buffer.size
        }
        override fun stop() { stopped.set(true) }
        override fun release() {}
    }

    private fun demo(case: String) {
        val power = context.getSystemService(android.os.PowerManager::class.java)
        val keyguard = context.getSystemService(android.app.KeyguardManager::class.java)
        assertTrue("phone must be unlocked with the screen on (owner step); the demo never unlocks it",
            power.isInteractive && !keyguard.isKeyguardLocked)
        val showKeyboard = { SelfRotationProbeActivity.current?.showKeyboard(); Unit }
        if (!keys.futoSelected()) {
            instrumentation.startActivitySync(Intent(context, SelfRotationProbeActivity.Keep::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            Thread.sleep(600)
            status("$case: our keyboard still selected, handing back")
            keys.handBackToFuto(showKeyboard)
            instrumentation.runOnMainSync { SelfRotationProbeActivity.current?.finish() }
            Thread.sleep(500)
        }
        val futo = currentIme()
        assertTrue("current keyboard must be FUTO before the demo (${keys.selection()})", isFuto(futo))
        val fixture = SyntheticFixtureAudio.file(context.wiring.storage.labFolder, "continuous")
        assertTrue("synthetic fixture missing: push lab/issue36-inputs", fixture.isFile)
        val audio = SyntheticFixtureAudio.read(fixture)
        val starts = AtomicInteger()
        val wiring = context.overrideWiring { it.with(recorderFactory = { Recorder { FixtureInput(audio, starts) } }) }
        val run = UUID.randomUUID().toString()
        val earlier = history().map { it.id }.toSet()
        fun takeText() = history().firstOrNull { it.id !in earlier }?.text?.trim().orEmpty()
        RotationTrace.beginProbe(case, run)
        val marks = RotationTrace(traceFile)
        var passed = false
        try {
            instrumentation.startActivitySync(Intent(context, SelfRotationProbeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            Thread.sleep(600)
            keys.openFuto({ activity().showKeyboard() })
            Thread.sleep(400)
            keys.tapFutoVoiceKey()
            val explicitStart = keys.awaitOurPanelRecording({ count(run, "CAPTURE_STARTED") == 1 })
            if (explicitStart) status("$case: explicit start was needed")
            until(45_000, "speech before rotation in History") { takeText().isNotBlank() }
            Thread.sleep(1_000)
            val before = takeText()

            marks.event(RotationEvent.PROBE_ROTATE_REQUESTED, flag = true)
            val rotatedAt = SystemClock.uptimeMillis()
            instrumentation.runOnMainSync { activity().rotate(landscape = true) }
            Thread.sleep(500)
            until(ROTATION_HOLD_GAP_MS + 2_000, "panel back recording after rotation") {
                statusText() == context.getString(R.string.status_recording) && ours(R.id.microphone)?.isEnabled == true
            }
            val panelBackMs = SystemClock.uptimeMillis() - rotatedAt
            assertTrue("take ended during rotation", rows(run).none { it.getString("event").startsWith("TERMINAL_") })
            until(45_000, "speech after rotation in History") {
                takeText().let { it.isNotBlank() && it != before }
            }
            Thread.sleep(1_500)
            assertTrue("panel lost before Stop", ours(R.id.microphone) != null)
            assertTrue(ours(R.id.microphone)!!.performAction(AccessibilityNodeInfo.ACTION_CLICK))
            until(30_000, "take terminal") { rows(run).any { it.getString("event").startsWith("TERMINAL_") } }
            until(5_000, "FUTO restored by Stop") { currentIme() == futo }
            Thread.sleep(500)
            var inserted = ""
            instrumentation.runOnMainSync { inserted = activity().editor.text.toString().trim() }

            val terminal = rows(run).last { it.getString("event").startsWith("TERMINAL_") }.getString("event")
            val commits = count(run, "COMMIT_ACCEPTED")
            val captures = count(run, "CAPTURE_STARTED")
            val tail = before.takeLast(40)
            val at = inserted.indexOf(tail)
            val beforeInserted = tail.isNotEmpty() && at >= 0
            val afterInserted = beforeInserted && inserted.length - (at + tail.length) >= 10
            val insertedOnce = beforeInserted && inserted.indexOf(tail, at + 1) < 0
            marks.event(RotationEvent.PROBE_ROTATE_REQUESTED, flag = false)
            instrumentation.runOnMainSync { activity().rotate(landscape = false) }
            Thread.sleep(1_500)
            instrumentation.runOnMainSync { activity().hideKeyboard() }
            Thread.sleep(500)
            marks.close()
            RotationTrace.finishProbe(10_000)
            val summary = JSONObject()
                .put("case", case)
                .put("terminal", terminal)
                .put("commitAccepted", commits)
                .put("captureStarted", captures)
                .put("recorderStarts", starts.get())
                .put("panelBackRecordingMs", panelBackMs)
                .put("speechBeforeInserted", beforeInserted)
                .put("speechAfterInserted", afterInserted)
                .put("insertedOnce", insertedOnce)
                .put("futoRestored", currentIme() == futo)
                .put("serviceDestroyed", rows(run).any { it.getString("event") == "SERVICE_DESTROY" })
            File(context.wiring.storage.labFolder, "issue52").mkdirs()
            File(context.wiring.storage.labFolder, "issue52/demo-$case-$run.json").writeText(summary.toString(2))
            status("$case summary: $summary")
            assertEquals(1, captures)
            assertEquals(1, starts.get())
            assertEquals("TERMINAL_COMPLETED", terminal)
            assertEquals(1, commits)
            assertTrue("speech before rotation not inserted", beforeInserted)
            assertTrue("speech after rotation not inserted", afterInserted)
            assertTrue("text not inserted exactly once", insertedOnce)
            assertTrue("keyboard not restored to FUTO (${keys.selection()})", currentIme() == futo)
            passed = true
        } finally {
            RotationTrace.abortProbe()
            if (!passed && !keys.futoSelected() && !keys.handBackToFuto(showKeyboard)) status("$case: hand-back failed")
            wiring.close()
            instrumentation.runOnMainSync { SelfRotationProbeActivity.current?.finish() }
            if (!passed && currentIme() != futo) status("WARNING: keyboard not restored (${keys.selection()})")
        }
    }
}
