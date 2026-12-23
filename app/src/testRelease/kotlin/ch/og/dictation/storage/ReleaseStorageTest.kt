package ch.og.dictation.storage

import ch.og.dictation.DictationApplication
import ch.og.dictation.R
import ch.og.dictation.Wiring
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.dictionary.DictionaryInput
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.history.HistoryNotice
import ch.og.dictation.history.copyHistoryText
import ch.og.dictation.history.historyNotices
import ch.og.dictation.overrideWiring
import ch.og.dictation.wiring
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.pm.PackageManager
import android.view.ContextThemeWrapper
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.shadows.ShadowApplication
import org.robolectric.shadows.ShadowToast

@RunWith(RobolectricTestRunner::class)
class ReleaseStorageTest {
    private val app get() = RuntimeEnvironment.getApplication()

    @Test fun historyIsTheOwnersHistory() {
        val root = app.wiring.storage.historyRoot
        assertEquals(File(app.noBackupFilesDir, "history"), root)
        assertTrue(root.path, root.path.endsWith("/no_backup/history"))
    }

    @Test fun takeRecordsLieWhereAndroidBacksNothingUp() {
        val root = app.wiring.storage.takeRecordsRoot
        assertEquals(File(app.noBackupFilesDir, "take-records"), root)
        assertTrue(root.path, root.path.endsWith("/no_backup/take-records"))
    }

    @Test fun theDictionaryIsTheOwnersDictionary() {
        val root = app.wiring.storage.dictionaryRoot
        assertEquals(File(app.filesDir, "dictionary"), root)
        assertTrue(root.path, root.path.endsWith("/files/dictionary"))
        val store = DictionaryStore(root, File(root, "none"))
        store.commit(store.prepare(listOf("Owner term")), store.read())
        assertEquals(listOf("Owner term"), app.wiring.engine.dictionaryStore().read().entries)
        assertTrue(File(app.filesDir, "dictionary/current.json").isFile)
    }

    @Test fun historyNoticesAndSettingsAreTheOwners() {
        app.getSharedPreferences("history_notices", 0).edit().putStringSet("pending", setOf("INCOMPLETE")).commit()
        app.getSharedPreferences("settings", 0).edit().putBoolean("benchmark", true).commit()
        assertEquals(setOf(HistoryNotice.INCOMPLETE), historyNotices(app).pending())
        assertTrue(app.wiring.storage.settings.flag("benchmark"))
        historyNotices(app).record(HistoryNotice.SAVE)
        app.wiring.storage.settings.setFlag("benchmark", false)
        assertEquals(setOf("INCOMPLETE", "SAVE"), app.getSharedPreferences("history_notices", 0).getStringSet("pending", null))
        assertFalse(app.getSharedPreferences("settings", 0).getBoolean("benchmark", true))
        assertTrue(File(app.dataDir, "shared_prefs/history_notices.xml").isFile)
        assertEquals(setOf("INCOMPLETE", "SAVE"), Wiring.forApp(app).storage.historyNotices.names("pending"))
    }

    @Test fun aTemporaryRootKeepsNoticesAndSettingsUnderTheOwnersNames() {
        val base = Files.createTempDirectory("storage").toFile()
        Storage.under(base).historyNotices.setNames("pending", setOf("DELETE"))
        Storage.under(base).settings.setFlag("benchmark", true)
        assertEquals(setOf("DELETE"), Storage.under(base).historyNotices.names("pending"))
        assertTrue(Storage.under(base).settings.flag("benchmark"))
        assertEquals(setOf("history_notices.xml", "settings.xml"), File(base, "shared_prefs").list()!!.toSet())
        base.deleteRecursively()
    }

    @Test fun historyCopyPutsPlainTextOnTheSystemClipboardAndLetsAndroidConfirm() {
        val system = app.getSystemService(ClipboardManager::class.java)
        system.clearPrimaryClip()
        copyHistoryText(app, "Owner transcript")
        assertNull(ShadowToast.getTextOfLatestToast())
        val clip = system.primaryClip!!
        assertEquals("Owner transcript", clip.getItemAt(0).text.toString())
        assertEquals("Transcript", clip.description.label.toString())
        assertFalse("no sensitive-content flag, by owner decision", clip.description.extras?.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE) ?: false)
        app.wiring.storage.clipboard.copy("Second owner transcript")
        assertEquals("Second owner transcript", system.primaryClip!!.getItemAt(0).text.toString())
        val base = Files.createTempDirectory("storage").toFile()
        Storage.under(base).clipboard.copy("Temporary transcript")
        assertEquals("Temporary transcript", File(base, "clipboard").readText())
        assertEquals("Second owner transcript", system.primaryClip!!.getItemAt(0).text.toString())
        base.deleteRecursively()
    }

    @Test fun dictionaryEditingKeepsTheNativeClipboard() {
        val field = DictionaryInput(ContextThemeWrapper(app, R.style.Theme_Dictation), null)
        assertTrue(field.requestFocus())
        val system = app.getSystemService(ClipboardManager::class.java)
        system.setPrimaryClip(ClipData.newPlainText("fixture", "entry"))
        field.setText("test draft")
        field.setSelection(5, 10)
        assertTrue(field.onTextContextMenuItem(android.R.id.paste))
        assertEquals("test entry", field.text.toString())
        field.setSelection(5, 10)
        assertTrue(field.onTextContextMenuItem(android.R.id.copy))
        assertEquals("entry", system.primaryClip?.getItemAt(0)?.text?.toString())
        assertEquals("test entry", field.text.toString())
        field.setSelection(0, 5)
        assertTrue(field.onTextContextMenuItem(android.R.id.cut))
        assertEquals("test ", system.primaryClip?.getItemAt(0)?.text?.toString())
        assertEquals("entry", field.text.toString())
    }

    @Test fun aTemporaryRootKeepsThePaths() {
        val base = Files.createTempDirectory("storage").toFile()
        app.overrideWiring { it.with(storage = Storage.under(base)) }.use {
            assertEquals(File(base, "no_backup/history"), app.wiring.storage.historyRoot)
            assertEquals(File(base, "files/dictionary"), app.wiring.storage.dictionaryRoot)
        }
        base.deleteRecursively()
    }

    @Test fun aSecondProcessGetsTheSameStorage() {
        val main = app.wiring.storage.historyRoot
        ShadowApplication.setProcessName("ch.og.dictation:other")
        try {
            assertEquals(main, Wiring.forApp(app).storage.historyRoot)
            assertEquals(main, (app as DictationApplication).wiring.storage.historyRoot)
        } finally { ShadowApplication.setProcessName("ch.og.dictation") }
    }

    @Test fun recordingsLieWhereAndroidBacksNothingUpAndTheLabFolderIsTheOwners() {
        val storage = app.wiring.storage
        assertEquals(File(app.noBackupFilesDir, "benchmark"), storage.recordingsRoot)
        assertTrue(storage.recordingsRoot.path, storage.recordingsRoot.path.endsWith("/no_backup/benchmark"))
        assertEquals(File(app.filesDir, "lab"), storage.labFolder)
        assertTrue(storage.labFolder.path, storage.labFolder.path.endsWith("/files/lab"))
        assertEquals(storage.recordingsRoot, Wiring.forApp(app).storage.recordingsRoot)
        val base = Files.createTempDirectory("storage").toFile()
        assertEquals(File(base, "no_backup/benchmark"), Storage.under(base).recordingsRoot)
        assertEquals(File(base, "files/lab"), Storage.under(base).labFolder)
        base.deleteRecursively()
    }

    @Test fun aStateWriteThatFailsKeepsWhatWasStored() {
        val base = Files.createTempDirectory("storage").toFile()
        val state = Storage.under(base).collectionState
        assertTrue(state.setNumber("GERMAN", 2))
        assertTrue(File(base, "no_backup/collected-takes.xml.part").mkdirs())
        assertFalse(state.setNumber("GERMAN", 3))
        assertEquals(2, state.number("GERMAN"))
        base.deleteRecursively()
    }

    @Test fun releaseCollectsOnlyOnceTheOwnerSwitchesItOnWhateverTheOldSwitchSays() {
        assertFalse(app.wiring.storage.collectsWithoutOptIn)
        app.getSharedPreferences("settings", 0).edit().putBoolean("benchmark", true).commit()
        assertFalse(CollectedTakeStore.collects(app))
        CollectedTakeStore.of(app.wiring.storage).optedIn = true
        assertTrue(CollectedTakeStore.collects(app))
        CollectedTakeStore.of(app.wiring.storage).optedIn = false
        assertFalse(CollectedTakeStore.collects(app))
    }

    @Test fun theBuildMarkerNamesTheOwnerLayout() {
        val marker = app.packageManager.getApplicationInfo(app.packageName, PackageManager.GET_META_DATA)
            .metaData.getString("ch.og.dictation.build")!!
        assertTrue(marker, Regex("layout=owner;commit=[0-9a-f]{40};hash=[0-9a-f]{64}").matches(marker))
    }

    @Test fun releaseKeepsItsPackageAndKeyboardLabel() {
        assertEquals("ch.og.dictation", app.packageName)
        assertEquals("Local dictation", app.getString(R.string.ime_label))
    }
}
