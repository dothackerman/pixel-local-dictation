package ch.og.dictation.labrun

import ch.og.dictation.diagnostics.TracePhase
import ch.og.dictation.wiring
import ch.og.dictation.recognition.Engine
import ch.og.dictation.take.TakeOutcome
import android.content.Context
import android.os.SystemClock
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PipelineTest {
    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private val dir = LabRun.inputs("benchmark")

    @Test fun savedTakesThroughTheServicePipeline() = LabRun.measure("PipelineTest.savedTakesThroughTheServicePipeline") { lab -> replay(lab) }

    private fun replay(lab: File) {
        val takes = dir.listFiles { f -> f.name.endsWith(".wav") }.orEmpty().sortedBy { it.name }
        assumeTrue("no takes in the lab-run input folder: stage WAVs in DIR/labrun-inputs/benchmark/ and run phone push DIR", takes.isNotEmpty())
        ctx.wiring.engine.warmUp()
        val out = JSONArray()
        for (f in takes) {
            val b = ByteBuffer.wrap(f.readBytes()).order(ByteOrder.LITTLE_ENDIAN).apply { position(44) }
            val x = FloatArray(b.remaining() / 2) { b.short / 32768f }
            val previews = java.util.Collections.synchronizedList(ArrayList<String>())
            val result = replaySession(ctx.wiring.engine.runtime(), x, paced = false) { previews.add(it) }
            assertTrue("session failed: ${result.outcome}", result.outcome == TakeOutcome.COMPLETED)
            val text = requireNotNull(result.text)
            Log.i("PipelineTest", "pipeline ${f.name}: ${previews.size} previews, ${text.length} characters, " +
                "${text.split(Regex("\\s+")).size} words")
            assertTrue("empty transcript for ${f.name}", text.isNotBlank())
            out.put(JSONObject().put("file", f.name).put("text", text).put("previews", previews.size)
                .put("finishMs", (result.eventsNs.getValue(TracePhase.FINAL_READY) - result.eventsNs.getValue(TracePhase.STOP_REQUESTED)) / 1e6))
        }
        File(lab, "pipeline.json").writeText(JSONObject().put("takes", out)
            .put("timingProtocol", "dictation-session-replay-v1").put("editor", "simulated").toString(2))
    }
}