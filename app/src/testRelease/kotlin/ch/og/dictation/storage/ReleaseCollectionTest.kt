package ch.og.dictation.storage

import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.collectedtake.TAKES_PER_GROUP
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.wiring
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.text.InputType
import android.view.View
import android.view.inputmethod.EditorInfo
import java.io.File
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
import org.xmlpull.v1.XmlPullParser

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
@LooperMode(LooperMode.Mode.PAUSED)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ReleaseCollectionTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val collected get() = File(app.filesDir, "benchmark")
    private val bench = TakeBench()

    @After fun tearDown() {
        bench.close()
        collected.deleteRecursively()
        app.wiring.storage.takeRecordsRoot.deleteRecursively()
    }

    private fun switchOn() = app.wiring.storage.settings.setFlag("collect_takes", true)

    private fun TakeBench.take(info: EditorInfo? = editor()) {
        step("open on a text field") { open(info) }
        step("speech") { speak() }
        step("Stop") { press(R.id.microphone) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
        settleHistory()
    }

    private fun files() = collected.listFiles().orEmpty().sortedBy { it.extension }

    private fun fills() = CollectionGroup.entries.map { CollectedTakeStore.of(app.wiring.storage).fill(it) }

    private fun marker() = bench.panel.findViewById<View>(R.id.benchmark_banner).visibility

    @Test fun withTheSwitchOnATakeIsMarkedAndCollectedForItsLanguageGroup() {
        switchOn()
        bench.take()
        assertEquals(View.VISIBLE, marker())
        assertEquals(listOf("json", "wav"), files().map { it.extension })
        assertEquals("first words", JSONObject(files()[0].readText()).getString("text"))
        assertEquals(listOf(0, 0, 1), fills())
    }

    @Test fun nothingIsSavedBeforeTheOwnerSwitchesCollectionOn() {
        bench.take()
        assertEquals(1, bench.commits())
        assertEquals(View.GONE, marker())
        assertEquals(emptyList<File>(), files())
        assertEquals(listOf(0, 0, 0), fills())
    }

    @Test fun takesInPrivateFieldsAreNeverCollected() {
        bench.close()
        switchOn()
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

    @Test fun discardedAndCancelledTakesAreNeverCollected() {
        bench.close()
        switchOn()
        TakeBench(perTakeMicrophones = true).use { bench ->
            val inputs = List(3) { FakeMicrophone() }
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
            assertEquals(listOf("discard", "cancel"),
                app.wiring.storage.takeRecordsRoot.listFiles()!!.single().readLines().map { JSONObject(it).getString("take.outcome") })
            assertEquals(emptyList<File>(), files())
            bench.unlock()
            bench.press(R.id.microphone)
            take(3) { press(R.id.microphone) }
            assertEquals("the finished take after them is", listOf("json", "wav"), files().map { it.extension })
        }
    }

    @Test fun switchingOffDuringATakeDoesNotChangeWhatTheTakeStartedWith() {
        switchOn()
        with(bench) {
            step("open on a text field") { open() }
            step("speech") { speak() }
            app.wiring.storage.settings.setFlag(CollectedTakeStore.OPT_IN, false)
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
            settleHistory()
        }
        assertEquals(listOf("json", "wav"), files().map { it.extension })
    }

    @Test fun switchingOnDuringATakeDoesNotCollectIt() {
        with(bench) {
            step("open on a text field") { open() }
            step("speech") { speak() }
            switchOn()
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
            settleHistory()
        }
        assertEquals(emptyList<File>(), files())
    }

    @Test fun whenEveryGroupIsFullNoTakeIsMarkedOrCollected() {
        switchOn()
        CollectionGroup.entries.forEach { app.wiring.storage.collectedTakeCounts.setNumber(it.name, TAKES_PER_GROUP) }
        bench.take()
        assertEquals(1, bench.commits())
        assertEquals(View.GONE, marker())
        assertEquals(emptyList<File>(), files())
    }

    @Test fun aTakeOfAFullGroupIsMarkedButNotCollected() {
        switchOn()
        app.wiring.storage.collectedTakeCounts.setNumber(CollectionGroup.UNCLEAR.name, TAKES_PER_GROUP)
        bench.take()
        assertEquals(View.VISIBLE, marker())
        assertEquals(emptyList<File>(), files())
        assertEquals(listOf(0, 0, TAKES_PER_GROUP), fills())
    }

    @Test fun clearingHistoryLeavesCollectedTakes() {
        switchOn()
        bench.take()
        fun contents() = files().associate { it.name to it.readBytes().toList() }
        val before = contents()
        HistoryIo.executor.submit {
            val history = HistoryIo.store(bench.historyRoot)
            history.clear(history.clearableIds())
        }.get()
        assertEquals(emptyList<Any>(), bench.historyRows())
        assertEquals(2, before.size)
        assertEquals(before, contents())
    }

    @Test fun collectedTakesAreExcludedFromBackupAndDeviceTransfer() {
        switchOn()
        bench.take()
        assertEquals(2, files().size)
        for (file in files()) assertTrue(file.path, file.canonicalPath.startsWith(app.dataDir.canonicalPath + File.separator))
        assertEquals(0, app.applicationInfo.flags and ApplicationInfo.FLAG_ALLOW_BACKUP)
        val rules = app.resources.getXml(R.xml.data_extraction_rules)
        val entries = mutableListOf<String>()
        while (rules.next() != XmlPullParser.END_DOCUMENT) {
            if (rules.eventType != XmlPullParser.START_TAG) continue
            entries += listOfNotNull(rules.name, rules.getAttributeValue(null, "domain"),
                rules.getAttributeValue(null, "path")).joinToString(" ")
        }
        assertEquals(listOf("data-extraction-rules", "cloud-backup", "exclude root", "device-transfer", "exclude root"), entries)
    }

    @Test fun theMergedReleaseManifestAsksForTheMicrophoneOnly() {
        val asked = app.packageManager.getPackageInfo(app.packageName, PackageManager.GET_PERMISSIONS).requestedPermissions
        assertEquals(listOf("android.permission.RECORD_AUDIO"), asked.orEmpty().toList())
    }
}
