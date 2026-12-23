package ch.og.dictation.storage

import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.wiring
import java.io.File
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.annotation.LooperMode
import org.robolectric.shadows.ShadowLog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
@LooperMode(LooperMode.Mode.PAUSED)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ReleaseTakeRecordTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val marker = "Quittenmarker"
    private var recognizerFails = false
    private val bench = TakeBench(perTakeMicrophones = true, recognize = {
        val said = "Ich nenne dir $marker"
        if (recognizerFails) error(said) else said
    })

    @Before fun startLog() { ShadowLog.reset() }

    @After fun tearDown() { bench.close() }

    private fun recordFiles() = app.wiring.storage.takeRecordsRoot.walkTopDown().filter { it.isFile }.toList()

    private fun records() = recordFiles().flatMap { it.readLines() }.map(::JSONObject)

    private fun take(input: FakeMicrophone, number: Int, end: TakeBench.() -> Unit) {
        with(bench) {
            feed(input, 1000, number)
            decode.drain()
            end()
            input.releaseGate?.countDown()
            finish()
            settleHistory()
        }
    }

    private fun logged() = ShadowLog.getLogs().joinToString("\n") {
        listOfNotNull(it.tag, it.msg, it.throwable?.stackTraceToString()).joinToString(" ")
    }

    @Test fun theWordsOfATakeReachNoRecordFileAndNoSystemLog() {
        val inputs = List(5) { FakeMicrophone() }
        bench.plug(*inputs.toTypedArray())
        bench.open(bench.editor(pkg = "org.example.chat"))
        take(inputs[0], 1) { press(R.id.microphone) }
        bench.press(R.id.microphone)
        take(inputs[1], 2) { press(R.id.back); press(R.id.choice_discard) }
        bench.press(R.id.microphone)
        take(inputs[2], 3) { lock() }
        recognizerFails = true
        bench.unlock(bench.editor(pkg = "org.example.chat"))
        bench.press(R.id.microphone)
        take(inputs[3], 4) { press(R.id.microphone) }
        recognizerFails = false
        bench.accepts = false
        bench.press(R.id.microphone)
        take(inputs[4], 5) { press(R.id.microphone) }

        assertEquals(listOf("stop", "discard", "cancel", "stop", "stop"), records().map { it.getString("take.outcome") })
        assertEquals(listOf(true, false, false, false, false), records().map { it.getBoolean("take.insertion.succeeded") })
        assertEquals("the first and the refused take's words reached the field", List(2) { "Ich nenne dir $marker" },
            bench.firstField.values.single().inserted.map { it.trim() })
        assertEquals("de", records().first().getString("language"))
        for (file in recordFiles()) {
            val text = file.readText()
            assertTrue(text, !text.contains(marker, ignoreCase = true) && !text.contains("nenne", ignoreCase = true))
        }
        assertTrue(logged(), "RECORDING_STARTED" in logged() && "TAKE_FAILED" in logged())
        assertTrue(logged().lines().filter { it.contains(marker, ignoreCase = true) }.toString(),
            !logged().contains(marker, ignoreCase = true))
    }
}
