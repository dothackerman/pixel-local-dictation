package ch.og.dictation.storage

import ch.og.dictation.take.getOrHang
import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.collectedtake.TAKES_PER_GROUP
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.wiring
import android.content.pm.PackageManager
import android.text.InputType
import android.view.View
import android.view.inputmethod.EditorInfo
import java.io.File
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

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
@LooperMode(LooperMode.Mode.PAUSED)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ReleaseCollectionTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val collected get() = File(app.noBackupFilesDir, "benchmark")
    private val bench = TakeBench()

    @After fun tearDown() {
        bench.close()
        collected.deleteRecursively()
        app.wiring.storage.takeRecordsRoot.deleteRecursively()
    }

    private fun store() = CollectedTakeStore.of(app.wiring.storage)

    private fun switchOn() { store().optedIn = true }

    private fun TakeBench.take(info: EditorInfo? = editor()) {
        step("open on a text field") { open(info) }
        step("speech") { speak() }
        step("Stop") { press(R.id.microphone) }
        step("microphone released") { releaseMicrophone() }
        step("text prepared") { finish() }
        settleHistory()
    }

    private fun switchOff() { store().optedIn = false }

    private fun files() = collected.listFiles().orEmpty().sortedBy { it.extension }

    private fun fills() = CollectionGroup.entries.map { store().fill(it) }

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
            switchOff()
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
        CollectionGroup.entries.forEach { app.wiring.storage.collectionState.setNumber(it.name, TAKES_PER_GROUP) }
        bench.take()
        assertEquals(1, bench.commits())
        assertEquals(View.GONE, marker())
        assertEquals(emptyList<File>(), files())
    }

    @Test fun aTakeOfAFullGroupIsMarkedButNotCollected() {
        switchOn()
        app.wiring.storage.collectionState.setNumber(CollectionGroup.UNCLEAR.name, TAKES_PER_GROUP)
        bench.take()
        assertEquals(View.VISIBLE, marker())
        assertEquals(emptyList<File>(), files())
        assertEquals(listOf(0, 0, TAKES_PER_GROUP), fills())
    }

    @Test fun withAStateThatCannotBeReadTheKeyboardWorksAndCollectsNothingUntilADeleteRewritesIt() {
        bench.close()
        for ((case, spoil) in unreadableStates) {
            switchOn()
            spoil(stateFile)
            TakeBench().use { bench ->
                bench.take()
                assertEquals(case, 1, bench.commits())
                assertEquals(case, View.GONE, bench.panel.findViewById<View>(R.id.benchmark_banner).visibility)
                assertEquals(case, emptyList<File>(), files())
                assertFalse(case, store().optedIn)
                assertTrue(case, store().full())
                assertTrue(case, store().deleteCollectedTakes())
            }
            assertTrue(case, stateFile.isFile)
            assertFalse("$case: a delete never turns collection on", store().optedIn)
            assertEquals(case, listOf(0, 0, 0), fills())
        }
    }

    @Test fun aTakeStillRunningWhenCollectedTakesAreDeletedIsNotSaved() {
        switchOn()
        with(bench) {
            step("open on a text field") { open() }
            step("speech") { speak() }
            assertTrue(store().deleteCollectedTakes())
            step("Stop") { press(R.id.microphone) }
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
            settleHistory()
        }
        assertEquals(1, bench.commits())
        assertEquals(emptyList<File>(), files())
        assertEquals(listOf(0, 0, 0), fills())
    }

    @Test fun aTakeWhoseTextTheFieldRejectsIsNeverCollected() {
        switchOn()
        bench.accepts = false
        bench.take()
        assertEquals("the field was asked once", 1, bench.commits())
        val record = JSONObject(app.wiring.storage.takeRecordsRoot.listFiles()!!.single().readLines().single())
        assertEquals("stop", record.getString("take.outcome"))
        assertEquals(false, record.getBoolean("take.insertion.succeeded"))
        assertEquals(emptyList<File>(), files())
        assertEquals(listOf(0, 0, 0), fills())
    }

    @Test fun theMarkerShowsWhatARunningTakeStartedWithAndTheSettingBetweenTakes() {
        switchOn()
        with(bench) {
            step("open on a text field") { open() }
            step("speech") { speak() }
            assertEquals("recording", View.VISIBLE, marker())
            switchOff()
            step("Stop") { press(R.id.microphone) }
            assertEquals("the running take keeps what it started with", View.VISIBLE, marker())
            step("microphone released") { releaseMicrophone() }
            step("text prepared") { finish() }
            settleHistory()
        }
        assertEquals(2, files().size)
        assertEquals("idle after it", View.GONE, marker())
        val service = bench.firstField.keys.single()
        fun showAgain(info: EditorInfo) = bench.step("the field again") { service.onStartInput(info, false) }
        switchOn()
        showAgain(bench.editor())
        assertEquals("switched on between takes", View.VISIBLE, marker())
        showAgain(bench.editor(privateField = true))
        assertEquals("a private field", View.GONE, marker())
        showAgain(bench.editor())
        switchOff()
        showAgain(bench.editor())
        assertEquals("switched off between takes", View.GONE, marker())
    }

    @Test fun everyFileACollectedTakeAndItsSwitchLeaveIsWhereNoBackupOrTransferReaches() {
        fun stored() = app.dataDir.walk().filter { it.isFile }.map { it.canonicalPath }.toSet()
        val before = stored()
        switchOn()
        bench.take()
        val noBackup = app.noBackupFilesDir.canonicalPath + File.separator
        val left = stored() - before
        assertEquals(emptyList<String>(), left.filterNot { it.startsWith(noBackup) }.sorted())
        val kept = left.map { it.removePrefix(noBackup) }
        assertEquals(listOf("json", "wav"), kept.filter { it.startsWith("benchmark/") }.map { it.substringAfterLast('.') }.sorted())
        assertTrue(kept.toString(), "collected-takes.xml" in kept)
    }

    @Test fun clearingHistoryLeavesCollectedTakes() {
        switchOn()
        bench.take()
        fun contents() = files().associate { it.name to it.readBytes().toList() }
        val before = contents()
        HistoryIo.executor.submit {
            val history = HistoryIo.store(bench.historyRoot)
            history.clear(history.clearableIds())
        }.getOrHang("the History thread ran the test's work")
        assertEquals(emptyList<Any>(), bench.historyRows())
        assertEquals(2, before.size)
        assertEquals(before, contents())
    }

    @Test fun theMergedReleaseManifestAsksForTheMicrophoneOnly() {
        val asked = app.packageManager.getPackageInfo(app.packageName, PackageManager.GET_PERMISSIONS).requestedPermissions
        assertEquals(listOf("android.permission.RECORD_AUDIO"), asked.orEmpty().toList())
    }
}
