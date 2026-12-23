package ch.og.dictation.storage

import ch.og.dictation.R
import ch.og.dictation.SettingsActivity
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.collectedtake.TAKES_PER_GROUP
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
import android.widget.TextView
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.After
import org.xmlpull.v1.XmlPullParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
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
    class Settings : SettingsActivity() {
        override fun onCreate(savedInstanceState: android.os.Bundle?) {
            setTheme(R.style.Theme_Dictation)
            super.onCreate(savedInstanceState)
        }
    }

    private val app get() = RuntimeEnvironment.getApplication()
    private val collected get() = File(app.filesDir, "benchmark")
    private val bench = TakeBench()

    @After fun tearDown() {
        bench.close()
        collected.deleteRecursively()
        app.wiring.storage.takeRecordsRoot.deleteRecursively()
    }

    private fun take() = bench.take(bench.editor())

    private fun TakeBench.take(info: EditorInfo?) {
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
        val banner = bench.panel.findViewById<TextView>(R.id.benchmark_banner)
        assertEquals(View.VISIBLE, banner.visibility)
        assertEquals("corpus collection: saving audio", banner.text.toString())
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

    @Test fun theLabBuildCountsTowardTheSameCapAndOffersNoSwitch() {
        app.wiring.storage.collectedTakeCounts.setNumber(CollectionGroup.UNCLEAR.name, TAKES_PER_GROUP - 1)
        take()
        assertEquals(listOf("json", "wav"), files().map { it.extension })
        assertEquals(TAKES_PER_GROUP, CollectedTakeStore.of(app.wiring.storage).fill(CollectionGroup.UNCLEAR))
        val settings = Robolectric.buildActivity(Settings::class.java).create().start().resume().visible().get()
        assertEquals(View.GONE, settings.findViewById<View>(R.id.collect_control).visibility)
        assertEquals("Unclear language: 300 of 300", settings.findViewById<TextView>(R.id.collect_fill_unclear).text.toString())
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
        fun field(type: Int, options: Int = 0): TakeBench.() -> EditorInfo? =
            { editor().apply { inputType = type; imeOptions = options } }
        val cases = linkedMapOf(
            "password" to field(text or InputType.TYPE_TEXT_VARIATION_PASSWORD),
            "visible password" to field(text or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD),
            "web password" to field(text or InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD),
            "number password" to field(InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD),
            "no learning" to field(text, EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING),
            "unclassified" to field(text or InputType.TYPE_TEXT_VARIATION_URI),
            "TYPE_NULL" to field(InputType.TYPE_NULL),
            "no editor" to { null },
            "short message" to field(text or InputType.TYPE_TEXT_VARIATION_SHORT_MESSAGE),
        )
        val collectedFor = cases.filter { (name, field) ->
            collected.deleteRecursively()
            TakeBench().use { bench ->
                bench.take(bench.field())
                assertEquals(name, 1, bench.commits())
                files().isNotEmpty()
            }
        }.keys
        assertEquals(setOf("short message"), collectedFor)
    }

    @Test fun aTakeWhoseRecordCannotBeWrittenIsStillCollected() {
        val folder = app.wiring.storage.takeRecordsRoot
        folder.parentFile!!.mkdirs()
        folder.writeText("not a folder")
        take()
        assertFalse(folder.isDirectory)
        folder.delete()
        assertEquals(listOf("json", "wav"), files().map { it.extension })
        assertEquals(TakeRecordField.entries.map { it.key }.toSet(),
            sidecar().getJSONObject("takeRecord").keys().asSequence().toSet())
    }

    @Test fun aTakeIsCollectedWhereTheWiringReadAtItsStartSays() {
        val other = Files.createTempDirectory("replaced-wiring").toFile()
        bench.wiring.set { start ->
            start.with(recorderFactory = {
                bench.wiring.set { it.with(storage = Storage.under(other)) }
                start.recorderFactory()
            })
        }
        take()
        assertEquals(listOf("json", "wav"), files().map { it.extension })
        assertEquals(emptyList<String>(), Storage.under(other).recordingsRoot.list().orEmpty().toList())
        other.deleteRecursively()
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
        val transfer = transferRules()
        assertTrue(transfer.toString(), transfer.none { it.first == "include" })
        val excluded = transfer.filter { it.first == "exclude" && it.third == null }.mapNotNull {
            when (it.second) { "root" -> app.dataDir; "file" -> app.filesDir; else -> null }
        }
        assertTrue(transfer.toString(), excluded.any { collected.canonicalFile.startsWith(it.canonicalFile) })
    }

    private fun transferRules(): List<Triple<String, String?, String?>> {
        val rules = app.resources.getXml(R.xml.data_extraction_rules)
        val entries = mutableListOf<Triple<String, String?, String?>>()
        var section: String? = null
        while (rules.next() != XmlPullParser.END_DOCUMENT) {
            if (rules.eventType != XmlPullParser.START_TAG) continue
            if (rules.name == "include" || rules.name == "exclude") {
                if (section == "device-transfer") entries += Triple(rules.name,
                    rules.getAttributeValue(null, "domain"), rules.getAttributeValue(null, "path"))
            } else section = rules.name
        }
        return entries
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
