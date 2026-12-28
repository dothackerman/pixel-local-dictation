package ch.og.dictation.takerecord

import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.storage.Storage
import ch.og.dictation.take.ROTATION_HOLD_GAP_MS
import ch.og.dictation.take.ROTATION_SETTLE_MS
import android.text.InputType
import android.view.Surface
import android.view.inputmethod.EditorInfo
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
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
class TakeRecordTest {
    private val folder get() = File(RuntimeEnvironment.getApplication().noBackupFilesDir, "take-records")
    private var bench = TakeBench()

    @After fun tearDown() { bench.close() }

    private fun records() = folder.listFiles().orEmpty().sortedBy { it.name }.flatMap { it.readLines() }.map(::JSONObject)

    private fun JSONObject.keySet() = keys().asSequence().toSet()

    private fun TakeBench.stoppedTake() {
        step("open on a text field") { open() }
        step("speech") { speak() }
        step("Stop") { press(R.id.microphone) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
    }

    private fun TakeBench.recording() {
        step("open on a text field") { open() }
        step("speech") { speak() }
    }

    private fun assertOneRecord(outcome: String, inserted: Boolean) {
        val record = records().single()
        assertEquals(TakeRecordField.entries.map { it.key }.toSet(), record.keySet())
        assertEquals(outcome, record.getString("take.outcome"))
        assertEquals(inserted, record.getBoolean("take.insertion.succeeded"))
        assertEquals(if (inserted) 1 else 0, bench.commits())
    }

    @Test fun aTakeDiscardedWhileRecordingLeavesARecord() {
        with(bench) {
            recording()
            step("Cancel") { press(R.id.back) }
            step("Discard take") { press(R.id.choice_discard) }
            step("microphone released") { releaseMicrophone() }
            step("late decode") { finish() }
        }
        assertOneRecord("discard", inserted = false)
    }

    @Test fun aTakeDiscardedInTheStopWaitLeavesARecord() {
        with(bench) {
            recording()
            step("Stop") { press(R.id.microphone) }
            step("Cancel") { press(R.id.back) }
            step("Discard take") { press(R.id.choice_discard) }
            step("microphone released") { releaseMicrophone() }
            step("late decode") { finish() }
        }
        assertOneRecord("discard", inserted = false)
    }

    @Test fun aTakeThatEndsWithoutStopOrDiscardIsRecordedAsCancelled() {
        with(bench) {
            recording()
            step("screen locks") { lock() }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
        }
        assertOneRecord("cancel", inserted = false)
        assertEquals(JSONObject.NULL, records().single().get("take.undecoded_audio.duration"))
    }

    @Test fun aTakeInterruptedInTheStopWaitKeepsItsStop() {
        with(bench) {
            recording()
            step("Stop") { press(R.id.microphone) }
            step("screen locks") { lock() }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
        }
        assertOneRecord("stop", inserted = false)
    }

    @Test fun aRejectedInsertionIsRecordedAsNotSucceeded() {
        bench.accepts = false
        bench.stoppedTake()
        val record = records().single()
        assertEquals("stop", record.getString("take.outcome"))
        assertEquals(false, record.getBoolean("take.insertion.succeeded"))
    }

    private fun TakeBench.stoppedAfterRotation() {
        recording()
        step("turn") { rotate(Surface.ROTATION_90) }
        shows = false
        step("Stop") { press(R.id.microphone) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
    }

    @Test fun anInsertionConfirmedByTheSecondLookIsRecordedAsSucceeded() {
        with(bench) {
            stoppedAfterRotation()
            shows = true
            step("second look") { advance(100) }
        }
        assertOneRecord("stop", inserted = true)
    }

    @Test fun anInsertionTheSecondLookCannotConfirmIsRecordedAsNotSucceeded() {
        with(bench) {
            stoppedAfterRotation()
            assertEquals("not recorded before the insertion is judged", emptyList<String>(), records().map { it.toString() })
            step("second look") { advance(100) }
        }
        val record = records().single()
        assertEquals(1, bench.commits())
        assertEquals(false, record.getBoolean("take.insertion.succeeded"))
    }

    private fun targetOf(info: EditorInfo): Any {
        bench.open(info)
        bench.step("speech") { speak() }
        bench.step("Stop") { press(R.id.microphone) }
        bench.step("microphone released") { releaseMicrophone() }
        bench.step("text prepared") { finish() }
        return records().single().get("take.target_app")
    }

    @Test fun theTargetAppIsItsPackage() {
        assertEquals("org.example.chat", targetOf(bench.editor(pkg = "org.example.chat")))
    }

    @Test fun aPasswordFieldRecordsTheTargetAppAsPrivate() {
        assertEquals("private", targetOf(bench.editor(privateField = true, pkg = "org.example.chat")))
    }

    @Test fun aFieldThatAsksNotToBeLearnedFromRecordsTheTargetAppAsPrivate() {
        val info = bench.editor(pkg = "org.example.chat").apply { imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING }
        assertEquals("private", targetOf(info))
    }

    @Test fun aFieldWithoutATextTypeThatAsksNotToBeLearnedFromIsPrivateToo() {
        val info = bench.editor(pkg = "org.example.terminal").apply {
            inputType = InputType.TYPE_NULL
            imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
        }
        assertEquals("private", targetOf(info))
    }

    @Test fun whatIsNotAPackageNameIsNotRecorded() {
        assertEquals(JSONObject.NULL, targetOf(bench.editor(pkg = "Quittenmarker im Editor.")))
    }

    @Test fun aTakeThatRotatesIntoAPrivateFieldRecordsTheTargetAppAsPrivate() {
        with(bench) {
            open(editor(pkg = "org.example.chat"))
            step("speech") { speak() }
            step("turn onto a password field") { rotate(Surface.ROTATION_90, editor(privateField = true, pkg = "org.example.chat")) }
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
        }
        assertEquals("private", records().single().getString("take.target_app"))
    }

    @Test fun aTakeKeepsItsRecordWhereItsOpeningSaid() {
        val other = Files.createTempDirectory("other-storage").toFile()
        with(bench) {
            recording()
            wiring.set { it.with(storage = Storage.under(other)) }
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
        }
        assertEquals("stop", records().single().getString("take.outcome"))
        assertEquals(false, File(other, "no_backup/take-records").exists())
        other.deleteRecursively()
    }

    private fun TakeBench.stoppedAfterTurningOnto(info: EditorInfo, stopFirst: Boolean = false, settled: Boolean = false) {
        open(editor(pkg = "org.example.chat"))
        step("speech") { speak() }
        if (stopFirst) step("Stop") { press(R.id.microphone) }
        step("turn onto another field") { rotate(Surface.ROTATION_90, info) }
        if (settled) step("the panel settles") { advance(ROTATION_SETTLE_MS) }
        if (!stopFirst) step("Stop") { press(R.id.microphone) }
        step("any hold runs out") { advance(ROTATION_HOLD_GAP_MS) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
    }

    @Test fun aTakeThatRotatesIntoAFieldThatAsksNotToBeLearnedFromRecordsTheTargetAppAsPrivate() {
        val info = bench.editor(pkg = "org.example.chat").apply { imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING }
        bench.stoppedAfterTurningOnto(info)
        assertEquals("private", records().single().getString("take.target_app"))
        assertEquals(0, bench.historyRows().size)
    }

    @Test fun aPrivateFieldMetInTheStopWaitRecordsTheTargetAppAsPrivate() {
        bench.stoppedAfterTurningOnto(bench.editor(privateField = true, pkg = "org.example.chat"), stopFirst = true)
        assertEquals("private", records().single().getString("take.target_app"))
        assertEquals(0, bench.historyRows().size)
    }

    @Test fun aFieldHistoryCannotClassifyForgetsTheWordsButDidNotAskForTheAppToBeForgotten() {
        val info = bench.editor(pkg = "org.example.chat").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        }
        bench.stoppedAfterTurningOnto(info, settled = true)
        assertEquals("org.example.chat", records().single().getString("take.target_app"))
        assertEquals(0, bench.historyRows().size)
    }

    private fun recordOfATakeSaying(said: String): JSONObject {
        bench.close()
        bench = TakeBench(recognize = { said })
        bench.stoppedTake()
        return records().single()
    }

    @Test fun germanDictationIsRecordedUnderLanguageAsDe() {
        assertEquals("de", recordOfATakeSaying("Ich komme morgen um acht.").getString("language"))
    }

    @Test fun englishDictationIsRecordedUnderLanguageAsEn() {
        assertEquals("en", recordOfATakeSaying("I will send it to you tomorrow.").getString("language"))
    }

    @Test fun aTakeWithoutARecognisableLanguageHasNeitherDeNorEn() {
        assertEquals(JSONObject.NULL, recordOfATakeSaying("Okay.").get("language"))
    }

    @Test fun theRecordNamesTheConfigurationTheTakeRanOn() {
        bench.stoppedTake()
        val configuration = records().single().getString("take.configuration")
        assertEquals(bench.runtime.variant.recognizerLabel, configuration)
        assertTrue(configuration, configuration.startsWith("parakeet-v3-matmul8 family=parakeet decoding=greedy_search beam=none dictionary=none "))
    }

    @Test fun theRecordCarriesWhatTheTakeMeasured() {
        bench.stoppedTake()
        val record = records().single()
        assertEquals(1.0 / 16_000, record.getDouble("take.duration"), 1e-12)
        assertEquals(0, record.getInt("take.pause.count"))
        assertEquals(0, record.getJSONArray("take.pause.durations").length())
        assertEquals(0.0, record.getDouble("take.undecoded_audio.duration"), 0.0)
        assertTrue(record.getDouble("take.stop_wait.duration") > 0)
    }

    @Test fun aRecordThatCannotBeWrittenLeavesTheTakeAloneAndIsLoggedWithoutItsContent() {
        folder.parentFile!!.mkdirs()
        folder.writeText("not a folder")
        ShadowLog.reset()
        bench.close()
        bench = TakeBench(recognize = { "Ich nenne Quittenmarker" })
        bench.stoppedTake()

        assertEquals(1, bench.commits())
        val logged = ShadowLog.getLogs().joinToString("\n") { it.msg }
        assertTrue(logged, "TAKE_RECORD_WRITE_FAILED" in logged)
        assertTrue(logged, "Quittenmarker" !in logged)
        folder.delete()
    }

    @Test fun aRecordFileThatCannotBeRemovedLeavesTheTakeAloneAndIsLoggedWithoutItsContent() {
        val old = File(folder, "take-records-2000-01.jsonl")
        old.mkdirs()
        File(old, "Quittenmarker").writeText("")
        ShadowLog.reset()
        bench.close()
        bench = TakeBench(recognize = { "Ich nenne Quittenmarker" })
        bench.stoppedTake()

        assertEquals(1, bench.commits())
        val logged = ShadowLog.getLogs().joinToString("\n") { it.msg }
        assertTrue(logged, "TAKE_RECORD_REMOVAL_FAILED" in logged)
        assertTrue(logged, "TAKE_RECORD_WRITE_FAILED" !in logged)
        assertTrue(logged, "Quittenmarker" !in logged)
        old.deleteRecursively()
    }

    @Test fun aStoppedTakeLeavesOneRecordWithExactlyTheRegisteredFields() {
        bench.stoppedTake()
        val record = records().single()
        val specified = setOf("schema", "time", "take.duration", "take.pause.count", "take.pause.durations", "language",
            "take.target_app", "take.stop_wait.duration", "take.undecoded_audio.duration", "take.outcome",
            "take.insertion.succeeded", "take.configuration")
        assertEquals(specified, record.keySet())
        assertEquals("a written field is missing from the register", TakeRecordField.entries.map { it.key }.toSet(), record.keySet())
        assertEquals("dictation.usage/1", record.getString("schema"))
        assertEquals("stop", record.getString("take.outcome"))
        assertEquals(true, record.getBoolean("take.insertion.succeeded"))
    }
}
