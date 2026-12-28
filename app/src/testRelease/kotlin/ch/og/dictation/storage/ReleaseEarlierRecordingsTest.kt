package ch.og.dictation.storage

import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.wiring
import java.io.File
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowLog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class ReleaseEarlierRecordingsTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val earlier get() = File(app.filesDir, "benchmark")
    private val folder get() = File(app.noBackupFilesDir, "benchmark")

    @Before fun forgetTheLog() { ShadowLog.reset() }
    @After fun clean() {
        earlier.setWritable(true)
        earlier.deleteRecursively()
        folder.deleteRecursively()
    }

    private fun leave(dir: File, name: String, owner: String) {
        dir.mkdirs()
        File(dir, name).writeText(owner)
    }

    private fun leavePair(dir: File, name: String, owner: String) {
        leave(dir, "$name.wav", "$owner audio")
        leave(dir, "$name.json", "$owner text")
    }

    private fun contents(dir: File) = dir.listFiles().orEmpty().associate { it.name to it.readText() }

    private fun store() = CollectedTakeStore.of(app.wiring.storage)

    private fun failureLogged() = ShadowLog.getLogs().any { it.msg == "EARLIER_RECORDING_NOT_MOVED" }

    @Test fun earlierRecordingsMoveWhenTheProcessStartsAndNotWhenTheyAreRead() {
        leavePair(earlier, "a", "earlier")
        app.wiring.storage.recordingsRoot
        assertEquals(1, store().takeCount())
        assertTrue(store().keepsFiles())
        assertEquals(2, contents(earlier).size)
        assertFalse(folder.exists())
        startTheProcess()
        assertFalse(earlier.exists())
        assertEquals(mapOf("a.wav" to "earlier audio", "a.json" to "earlier text"), contents(folder))
        assertFalse(failureLogged())
    }

    @Test fun aRecordingWhoseNameIsTakenStaysWholeNothingIsOverwrittenAndADeleteTakesBoth() {
        leavePair(earlier, "a", "earlier")
        leavePair(earlier, "b", "earlier")
        leave(folder, "a.json", "newer text")
        startTheProcess()
        assertEquals(mapOf("a.wav" to "earlier audio", "a.json" to "earlier text"), contents(earlier))
        assertEquals(mapOf("a.json" to "newer text", "b.wav" to "earlier audio", "b.json" to "earlier text"), contents(folder))
        assertTrue(failureLogged())
        assertEquals(2, store().takeCount())
        assertTrue(store().deleteCollectedTakes())
        assertFalse(earlier.exists())
        assertFalse(folder.exists())
    }

    @Test fun aRecordingThatCannotBeMovedStaysAndADeleteSucceedsOnlyOnceItIsGone() {
        leavePair(earlier, "a", "earlier")
        assertTrue(earlier.setWritable(false))
        startTheProcess()
        assertEquals(2, contents(earlier).size)
        assertEquals(emptyMap<String, String>(), contents(folder))
        assertTrue(failureLogged())
        assertFalse(store().deleteCollectedTakes())
        assertEquals(2, contents(earlier).size)
        assertTrue(earlier.setWritable(true))
        assertTrue(store().deleteCollectedTakes())
        assertFalse(earlier.exists())
    }
}
