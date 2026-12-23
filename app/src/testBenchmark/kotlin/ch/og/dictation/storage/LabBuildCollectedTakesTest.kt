package ch.og.dictation.storage

import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.dictionary.DictionarySnapshot
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.recognition.Engine
import ch.og.dictation.recognition.ProvisionalBaseline
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.takerecord.TakeRecordField
import ch.og.dictation.wiring
import android.content.pm.ApplicationInfo
import android.text.InputType
import android.view.Surface
import android.view.View
import android.view.inputmethod.EditorInfo
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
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
class LabBuildCollectedTakesTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val collected get() = File(app.filesDir, "benchmark")
    private val bench = TakeBench()

    @After fun tearDown() {
        bench.close()
        collected.deleteRecursively()
        app.wiring.storage.takeRecordsRoot.deleteRecursively()
    }

    private fun take() = bench.take(bench.editor())

    private fun TakeBench.take(info: EditorInfo) {
        step("open on a text field") { open(info) }
        step("speech") { speak() }
        step("Stop") { press(R.id.microphone) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
        settleHistory()
    }

    private fun records() = app.wiring.storage.takeRecordsRoot.listFiles()!!.single().readLines().map(::JSONObject)

    private fun files() = collected.listFiles().orEmpty().sortedBy { it.extension }

    private fun sidecar() = JSONObject(files().single { it.extension == "json" }.readText())

    private fun record() = records().single()

    private fun JSONObject.values() = keys().asSequence().associateWith { get(it).toString() }

    @Test fun aFinishedTakeIsCollectedWithItsTranscriptConfigurationAndTakeRecord() {
        take()
        assertEquals(View.VISIBLE, bench.panel.findViewById<View>(R.id.benchmark_banner).visibility)
        assertEquals(listOf("json", "wav"), files().map { it.extension })
        assertEquals("one take, one base name", 1, files().map { it.nameWithoutExtension }.toSet().size)
        assertEquals("RIFF", String(files()[1].readBytes(), 0, 4, Charsets.US_ASCII))
        assertEquals(setOf("text", "configuration", "takeRecord"), sidecar().keys().asSequence().toSet())
        assertEquals("first words", sidecar().getString("text"))
        assertEquals(record().getString("take.configuration"), sidecar().getString("configuration"))
        val kept = sidecar().getJSONObject("takeRecord")
        assertEquals(TakeRecordField.entries.map { it.key }.toSet(), kept.keys().asSequence().toSet())
        assertEquals(record().values(), kept.values())
    }

    @Test fun discardedInterruptedFailedAndRefusedTakesAreNeverCollected() {
        bench.close()
        var fails = false
        TakeBench(perTakeMicrophones = true, recognize = { if (fails) error("synthetic decoder failure") else "words" }).use { bench ->
            val inputs = List(5) { FakeMicrophone() }
            bench.plug(*inputs.toTypedArray())
            fun take(number: Int, end: TakeBench.() -> Unit) = with(bench) {
                feed(inputs[number - 1], 1000, number)
                decode.drain()
                end()
                finish()
                settleHistory()
            }
            bench.open()
            take(1) { press(R.id.back); press(R.id.choice_discard) }
            bench.press(R.id.microphone)
            take(2) { lock() }
            bench.unlock()
            fails = true
            bench.press(R.id.microphone)
            take(3) { press(R.id.microphone) }
            fails = false
            bench.accepts = false
            bench.press(R.id.microphone)
            take(4) { press(R.id.microphone) }
            assertEquals(listOf("discard", "cancel", "stop", "stop"), records().map { it.getString("take.outcome") })
            assertEquals(emptyList<File>(), files())
            bench.accepts = true
            bench.press(R.id.back)
            bench.press(R.id.back)
            bench.press(R.id.microphone)
            take(5) { press(R.id.microphone) }
            assertEquals("the finished take after them is", listOf("json", "wav"), files().map { it.extension })
        }
    }

    @Test fun takesInFieldsHistoryDoesNotSaveAreNeverCollected() {
        bench.close()
        val text = InputType.TYPE_CLASS_TEXT
        val cases = linkedMapOf(
            "password" to (text or InputType.TYPE_TEXT_VARIATION_PASSWORD to 0),
            "visible password" to (text or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD to 0),
            "web password" to (text or InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD to 0),
            "number password" to (InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD to 0),
            "no learning" to (text to EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING),
            "unclassified" to (text or InputType.TYPE_TEXT_VARIATION_URI to 0),
            "short message" to (text or InputType.TYPE_TEXT_VARIATION_SHORT_MESSAGE to 0),
        )
        val collectedFor = cases.filter { (_, field) ->
            collected.deleteRecursively()
            TakeBench().use { bench ->
                bench.take(bench.editor().apply { inputType = field.first; imeOptions = field.second })
                assertEquals(1, bench.commits())
                files().isNotEmpty()
            }
        }.keys
        assertEquals(setOf("short message"), collectedFor)
    }

    @Test fun aTakeThatMeetsAPrivateFieldOnItsWayIsNeverCollected() {
        with(bench) {
            step("open on a text field") { open() }
            step("speech") { speak() }
            step("rotate onto a private field") { rotate(Surface.ROTATION_90, editor(privateField = true)) }
            advance(5_000)
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
            settleHistory()
        }
        assertEquals("private", record().getString("take.target_app"))
        assertEquals(emptyList<File>(), files())
    }

    @Test fun deletingAndClearingHistoryLeavesCollectedTakesAsTheyWere() {
        take()
        fun contents() = files().associate { it.name to it.readBytes().toList() }
        val before = contents()
        assertEquals(bench.historyRows().single().text, sidecar().getString("text"))
        HistoryIo.executor.submit {
            val history = HistoryIo.store(bench.historyRoot)
            history.delete(history.list().single().id)
            history.clear(history.clearableIds())
        }.get()
        assertEquals(emptyList<Any>(), bench.historyRows())
        assertEquals(before, contents())
    }

    @Test fun collectedTakesStayInTheAppsPrivateStorageWhichIsNeverBackedUp() {
        take()
        assertEquals(2, files().size)
        for (file in files()) assertTrue(file.path, file.canonicalPath.startsWith(app.dataDir.canonicalPath + File.separator))
        assertEquals(0, app.applicationInfo.flags and ApplicationInfo.FLAG_ALLOW_BACKUP)
    }

    @Test fun theWordsOfACollectedTakeReachNoSystemLogEvenWhenSavingFails() {
        ShadowLog.reset()
        collected.writeText("not a folder")
        take()
        collected.delete()
        bench.press(R.id.microphone)
        val logged = ShadowLog.getLogs().joinToString("\n") {
            listOfNotNull(it.tag, it.msg, it.throwable?.stackTraceToString()).joinToString(" ")
        }
        assertTrue(logged, "COLLECTED_TAKE_SAVE_FAILED" in logged)
        assertFalse(logged, "first words" in logged)
    }

    @Test fun nothingIsCollectedWhileTheProvisionalBaselineWritesLiveReceipts() {
        val lab = Files.createTempDirectory("live-receipts").toFile()
        File(lab, "issue11-dictionary.txt").writeText("Original\n")
        val baseline = requireNotNull(ProvisionalBaseline.load(lab,
            JSONObject(File("src/main/res/raw/candidate_a.json").readText())))
        val runtimes = object : Engine.Runtimes {
            override fun build(dictionary: DictionarySnapshot) = bench.runtime to baseline
            override fun requireAvailable(staged: DictionarySnapshot) = error("unused")
            override val modelLoads = 0
        }
        bench.wiring.set { it.with(engine = Engine({ DictionaryStore(File(lab, "store"), File(lab, "issue11-dictionary.txt")) },
            { true }, runtimes)) }
        take()
        assertEquals(1, bench.commits())
        assertEquals(emptyList<File>(), files())
        lab.deleteRecursively()
    }
}
