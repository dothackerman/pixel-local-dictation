package ch.og.dictation.storage

import ch.og.dictation.DictationApplication
import ch.og.dictation.R
import ch.og.dictation.Wiring
import ch.og.dictation.wiring
import android.content.ClipData
import android.content.ClipboardManager
import android.content.pm.PackageManager
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.shadows.ShadowApplication

@RunWith(RobolectricTestRunner::class)
class LabBuildStorageTest {
    private val app get() = RuntimeEnvironment.getApplication()

    @Test fun theLabAppKeepsItsDataWhereReleaseDoesInItsOwnStorage() {
        val storage = app.wiring.storage
        assertEquals(File(app.noBackupFilesDir, "history"), storage.historyRoot)
        assertEquals(File(app.filesDir, "dictionary"), storage.dictionaryRoot)
        assertEquals(File(app.filesDir, "benchmark"), storage.recordingsRoot)
        assertEquals(File(app.filesDir, "lab"), storage.labFolder)
        assertEquals(File(app.noBackupFilesDir, "test/history-ui-test"), storage.testHistoryRoot("history-ui-test"))
        assertEquals(File(app.filesDir, "test/scratch"), storage.scratchFolder)
        storage.settings.setFlag("benchmark", true)
        assertTrue(File(app.dataDir, "shared_prefs/settings.xml").isFile)
        storage.settings.setFlag("benchmark", false)
    }

    @Test fun theLabBuildMovesNoRecordingAtProcessStart() {
        val recording = File(app.filesDir, "benchmark/a.wav").apply { parentFile!!.mkdirs(); writeText("audio") }
        app.onCreate()
        assertEquals(null, app.wiring.storage.earlierRecordingsRoot)
        assertEquals("audio", recording.readText())
        assertFalse(File(app.noBackupFilesDir, "benchmark").exists())
        recording.delete()
    }

    @Test fun theLabBuildCollectsTakesWithoutAnOptIn() {
        assertTrue(app.wiring.storage.collectsWithoutOptIn)
    }

    @Test fun copyStaysInTheAppAndNeverReachesTheSystemClipboard() {
        val system = app.getSystemService(ClipboardManager::class.java)
        system.setPrimaryClip(ClipData.newPlainText("owner", "the owner's clipboard"))
        val storage = app.wiring.storage
        storage.clipboard.copy("Test transcript")
        assertEquals("Test transcript", storage.copiedText)
        app.wiring.storage.clipboard.copy("Second test transcript")
        assertEquals("Second test transcript", storage.copiedText)
        assertEquals("the owner's clipboard", system.primaryClip!!.getItemAt(0).text.toString())
        val base = Files.createTempDirectory("storage").toFile()
        val temporary = Storage.under(base)
        temporary.clipboard.copy("Third test transcript")
        assertEquals("Third test transcript", temporary.copiedText)
        assertFalse(File(base, "clipboard").exists())
        assertEquals("the owner's clipboard", system.primaryClip!!.getItemAt(0).text.toString())
        base.deleteRecursively()
    }

    @Test fun aSecondProcessGetsTheSameStorage() {
        val main = app.wiring.storage.historyRoot
        ShadowApplication.setProcessName(app.packageName + ":checkpoint_producer")
        try {
            assertEquals(main, Wiring.forApp(app).storage.historyRoot)
            assertEquals(main, (app as DictationApplication).wiring.storage.historyRoot)
        } finally { ShadowApplication.setProcessName(app.packageName) }
    }

    @Test fun theBuildMarkerNamesTheTestLayout() {
        val marker = app.packageManager.getApplicationInfo(app.packageName, PackageManager.GET_META_DATA)
            .metaData.getString("ch.og.dictation.build")!!
        assertTrue(marker, Regex("layout=test;commit=[0-9a-f]{40};hash=[0-9a-f]{64}").matches(marker))
    }

    @Test fun theLabAppIsItsOwnPackageWithItsOwnKeyboardLabel() {
        assertEquals("ch.og.dictation.lab", app.packageName)
        assertEquals("ch.og.dictation", R::class.java.packageName)
        assertEquals("Local dictation lab", app.getString(R.string.ime_label))
    }
}
