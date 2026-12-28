package ch.og.dictation.storage

import ch.og.dictation.R
import ch.og.dictation.SettingsActivity
import ch.og.dictation.TakeBench
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.overrideWiring
import ch.og.dictation.wiring
import android.content.DialogInterface
import android.os.Looper
import android.view.View
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import com.google.android.material.materialswitch.MaterialSwitch
import java.io.File
import java.nio.file.Files
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ActivityController
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.annotation.LooperMode
import org.robolectric.shadows.ShadowDialog
import org.w3c.dom.Element

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
@LooperMode(LooperMode.Mode.PAUSED)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ReleaseExportTest {
    class Page : SettingsActivity() {
        override fun onCreate(savedInstanceState: android.os.Bundle?) {
            setTheme(R.style.Theme_Dictation)
            super.onCreate(savedInstanceState)
        }
    }

    private val app get() = RuntimeEnvironment.getApplication()
    private val exportFolder get() = File(app.getExternalFilesDir(null), "export")
    private val records get() = File(app.noBackupFilesDir, "take-records")
    private val recordings get() = File(app.noBackupFilesDir, "benchmark")
    private val earlier get() = File(app.filesDir, "benchmark")

    @After fun clean() {
        for (folder in listOf(exportFolder, records, recordings, earlier)) folder.deleteRecursively()
        ShadowDialog.reset()
    }

    private fun store() = CollectedTakeStore.of(app.wiring.storage)

    private fun dictate() {
        store().optedIn = true
        TakeBench().use { bench ->
            bench.open(bench.editor())
            bench.speak()
            bench.press(R.id.microphone)
            bench.releaseMicrophone()
            bench.finish()
            bench.settleHistory()
        }
    }

    private fun files(folder: File) = folder.walkTopDown().filter { it.isFile }.toList()

    private fun idle() = shadowOf(Looper.getMainLooper()).idle()

    private fun controller() = Robolectric.buildActivity(Page::class.java).create().start().resume().visible()

    private fun open(): Page = controller().get()

    private fun Page.text(id: Int) = findViewById<TextView>(id).text.toString()

    private fun Page.export(): String {
        findViewById<View>(R.id.export_button).performClick()
        return outcome()
    }

    private fun Page.outcome(): String {
        val deadline = System.nanoTime() + 10_000_000_000
        do {
            Thread.sleep(5)
            idle()
        } while (text(R.id.export_status) == app.getString(R.string.export_running) && System.nanoTime() < deadline)
        return text(R.id.export_status)
    }

    private fun Page.confirmDelete() {
        findViewById<View>(R.id.benchmark_delete).performClick()
        idle()
        (ShadowDialog.getLatestDialog() as AlertDialog).getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
    }

    @Test fun nothingReachesTheExportFolderWithoutTheTap() {
        dictate()
        startTheProcess()
        val page = open()
        idle()
        assertTrue(files(records).isNotEmpty() && files(recordings).isNotEmpty())
        assertEquals(View.GONE, page.findViewById<View>(R.id.export_status).visibility)
        assertFalse(exportFolder.exists())
    }

    @Test fun oneTapMovesTakeRecordsAndCollectedTakesAndSaysHowMany() {
        dictate()
        earlier.mkdirs()
        for (name in listOf("20261001-080000-000.wav", "20261001-080000-000.json")) File(earlier, name).writeText(name)
        val line = files(records).single().readText()
        val pair = files(recordings).map { it.readBytes().toList() }.toSet()
        val page = open()
        assertEquals("Moved 1 Take record and 2 Collected takes to the export folder", page.export())
        assertEquals(View.VISIBLE, page.findViewById<View>(R.id.export_status).visibility)
        assertEquals(emptyList<File>(), files(records) + files(recordings) + files(earlier))
        assertEquals(line, files(File(exportFolder, "take-records")).single().readText())
        assertEquals(4, files(File(exportFolder, "collected-takes")).size)
        assertTrue(files(exportFolder).map { it.readBytes().toList() }.containsAll(pair))
        assertEquals("0 recordings saved", page.text(R.id.benchmark_stored))
        assertEquals("Unclear language: 1 of 300", page.text(R.id.collect_fill_unclear))
        assertTrue(page.findViewById<View>(R.id.export_button).isEnabled)
    }

    @Test fun withNothingToExportSettingsSaysSo() {
        assertEquals("Nothing to export", open().export())
    }

    @Test fun withoutAnExportFolderSettingsSaysExportFailedAndNothingMoves() {
        val base = Files.createTempDirectory("export").toFile()
        app.overrideWiring { it.with(storage = Storage.under(base) { null }) }.use {
            dictate()
            val before = files(base).toSet()
            assertEquals("Export failed", open().export())
            assertEquals(before, files(base).toSet())
        }
        base.deleteRecursively()
    }

    @Test fun aPageRebuiltDuringAnExportShowsItsOutcome() {
        dictate()
        val controller = controller()
        controller.get().findViewById<View>(R.id.export_button).performClick()
        controller.recreate()
        assertEquals("Moved 1 Take record and 1 Collected take to the export folder", controller.get().outcome())
    }

    private fun exportedRecords() = files(File(exportFolder, "take-records")).associate { it.name to it.readText() }

    private fun exportedTakes() = files(File(exportFolder, "collected-takes"))

    @Test fun deletingCollectedTakesRemovesTheExportedOnesAndNoTakeRecord() {
        dictate()
        val page = open()
        page.export()
        val exported = exportedRecords()
        assertEquals(1, exported.size)
        page.confirmDelete()
        assertEquals(emptyList<File>(), exportedTakes())
        assertEquals(exported, exportedRecords())
        assertEquals(View.GONE, page.findViewById<View>(R.id.export_status).visibility)
        assertEquals(0, store().fill(CollectionGroup.UNCLEAR))
    }

    private fun Page.delete() = findViewById<View>(R.id.benchmark_delete)

    private fun Page.switch() = findViewById<MaterialSwitch>(R.id.collect_switch)

    private fun offer(): AlertDialog? = (ShadowDialog.getLatestDialog() as AlertDialog?)?.takeIf { it.isShowing }

    private fun duringAnExport(page: Page, action: () -> Unit) {
        val busy = CountDownLatch(1)
        HistoryIo.executor.execute { busy.await(10, TimeUnit.SECONDS) }
        try {
            page.findViewById<View>(R.id.export_button).performClick()
            idle()
            action()
        } finally {
            busy.countDown()
        }
    }

    @Test fun deleteWaitsUntilARunningExportHasEnded() {
        dictate()
        val controller = controller()
        duringAnExport(controller.get()) {
            assertFalse(controller.get().delete().isEnabled)
            controller.recreate()
            assertFalse("a rebuilt page", controller.get().delete().isEnabled)
        }
        controller.get().outcome()
        assertTrue(controller.get().delete().isEnabled)
    }

    @Test fun switchingCollectionOffDuringAnExportOffersTheDeleteAfterIt() {
        dictate()
        val controller = controller()
        duringAnExport(controller.get()) {
            controller.get().switch().performClick()
            idle()
            assertFalse(store().optedIn)
            assertNull(offer())
            controller.recreate()
            assertNull("a rebuilt page", offer())
        }
        controller.get().outcome()
        assertEquals("Keep", offer()!!.getButton(DialogInterface.BUTTON_NEGATIVE).text.toString())
        val exported = exportedRecords()
        offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
        assertEquals(emptyList<File>(), exportedTakes())
        assertEquals(exported, exportedRecords())
        assertEquals(1, exported.size)
    }

    @Test fun collectionSwitchedOnAgainDuringAnExportIsOfferedNoDelete() {
        dictate()
        val page = open()
        duringAnExport(page) {
            page.switch().performClick()
            page.switch().performClick()
            idle()
        }
        page.outcome()
        assertTrue(store().optedIn)
        assertNull(offer())
    }

    private fun ActivityController<Page>.hide() = pause().stop()

    private fun ActivityController<Page>.leave() {
        get().finish()
        hide().destroy()
    }

    private val moved = "Moved 1 Take record and 1 Collected take to the export folder"

    @Test fun aPageShowsTheOutcomeOfItsExportAfterAnotherPageOpenedAndClosed() {
        dictate()
        val first = controller()
        duringAnExport(first.get()) {
            first.hide()
            val second = controller()
            assertFalse(second.get().findViewById<View>(R.id.export_button).isEnabled)
            second.leave()
            first.restart().start().resume()
        }
        assertEquals(moved, first.get().outcome())
        assertTrue(first.get().findViewById<View>(R.id.export_button).isEnabled)
        assertTrue(first.get().delete().isEnabled)
    }

    @Test fun everyOpenPageShowsTheOutcomeUntilTheLastOneCloses() {
        dictate()
        val pages = List(3) { controller() }
        assertEquals(moved, pages[0].get().export())
        for (page in pages) assertEquals(moved, page.get().text(R.id.export_status))
        pages[2].leave()
        pages[0].hide().restart().start().resume()
        assertEquals(moved, pages[0].get().text(R.id.export_status))
        pages[0].leave()
        pages[1].leave()
        assertEquals(View.GONE, open().findViewById<View>(R.id.export_status).visibility)
    }

    @Test fun aDeleteAndASwitchOnOnePageShowOnTheOther() {
        dictate()
        val first = open()
        first.export()
        dictate()
        val second = open()
        second.switch().performClick()
        idle()
        assertFalse(first.switch().isChecked)
        assertEquals("Unclear language: 2 of 300", second.text(R.id.collect_fill_unclear))
        offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
        assertEquals("0 recordings saved", first.text(R.id.benchmark_stored))
        assertEquals("Unclear language: 0 of 300", first.text(R.id.collect_fill_unclear))
        assertEquals(View.GONE, first.findViewById<View>(R.id.export_status).visibility)
    }

    private fun shownDialogs() = ShadowDialog.getShownDialogs().filter { it.isShowing }

    @Test fun aHiddenPageOffersNoDeleteAndThePageInFrontDoes() {
        dictate()
        val first = controller()
        duringAnExport(first.get()) {
            first.get().switch().performClick()
            first.hide()
        }
        first.get().outcome()
        assertEquals(0, shownDialogs().size)
        val second = controller()
        idle()
        assertEquals("Keep", offer()!!.getButton(DialogInterface.BUTTON_NEGATIVE).text.toString())
        offer()!!.getButton(DialogInterface.BUTTON_NEGATIVE).performClick()
        idle()
        second.leave()
        first.restart().start().resume()
        idle()
        assertEquals("the offer was answered", 0, shownDialogs().size)
    }

    @Test fun anOfferStaysUntilItIsAnsweredOnWhicheverPage() {
        dictate()
        val first = controller()
        first.get().switch().performClick()
        idle()
        val asked = offer()!!
        first.recreate()
        idle()
        assertFalse("the page that asked is gone", asked.isShowing)
        assertEquals("a rebuilt page asks again, once", 1, shownDialogs().size)
        first.hide()
        val second = controller()
        idle()
        offer()!!.cancel()
        idle()
        assertEquals("answered on one page, gone from both", 0, shownDialogs().size)
        second.recreate()
        idle()
        assertEquals(0, shownDialogs().size)
        assertTrue(store().keepsFiles())
    }

    @Test fun anExportStartedOnAnotherPageTakesTheDeleteConfirmationAway() {
        dictate()
        val first = open()
        val second = open()
        first.delete().performClick()
        idle()
        assertEquals(1, shownDialogs().size)
        duringAnExport(second) { assertEquals(0, shownDialogs().size) }
        assertEquals(moved, second.outcome())
    }

    @Test fun theExportFolderLiesInADomainThatIsNeitherBackedUpNorTransferred() {
        val external = app.getExternalFilesDir(null)!!
        assertEquals(external, app.wiring.storage.exportRoot!!.parentFile)
        val rules = DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .parse(File("src/main/res/xml/data_extraction_rules.xml")).documentElement
        for (section in listOf("cloud-backup", "device-transfer")) {
            val entries = (rules.getElementsByTagName(section).item(0) as Element).getElementsByTagName("exclude")
            val excluded = (0 until entries.length).map { entries.item(it) as Element }
                .filter { it.getAttribute("path") == "." }.map { it.getAttribute("domain") }
            assertTrue(section, "external" in excluded)
        }
    }
}
