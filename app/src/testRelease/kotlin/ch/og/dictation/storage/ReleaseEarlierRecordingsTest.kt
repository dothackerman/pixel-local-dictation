package ch.og.dictation.storage

import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.export.Export
import ch.og.dictation.export.ExportOutcome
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

    @Test fun aMoveCutOffAfterAnyFileIsFinishedAtTheNextStart() {
        val files = listOf("a.wav", "a.json", "b.wav", "b.json")
        for (cut in 0..files.size) {
            files.forEachIndexed { i, name -> leave(if (i < cut) folder else earlier, name, name) }
            startTheProcess()
            assertEquals("cut after $cut files", files.associateWith { it }, contents(folder))
            assertFalse("cut after $cut files", earlier.exists())
            assertEquals("cut after $cut files", 2, store().takeCount())
            folder.deleteRecursively()
        }
        assertFalse(failureLogged())
    }

    @Test fun onlyADescriptionWhoseAudioAloneMovedJoinsATakenName() {
        val cases = listOf(
            listOf("a.json") to listOf("a.wav", "a.json"),
            listOf("a.wav", "a.json") to listOf("a.wav"),
            listOf("a.wav") to listOf("a.json"),
            listOf("a.json") to listOf("a.wav", "a.json.part"),
        )
        for ((left, here) in cases) {
            left.forEach { leave(earlier, it, "earlier") }
            here.forEach { leave(folder, it, "newer") }
            ShadowLog.reset()
            startTheProcess()
            assertEquals("$left $here", left.associateWith { "earlier" }, contents(earlier))
            assertEquals("$left $here", here.associateWith { "newer" }, contents(folder))
            assertTrue("$left $here", failureLogged())
            earlier.deleteRecursively()
            folder.deleteRecursively()
        }
    }

    @Test fun halfARecordingIsNeitherCountedNorExportedButKeptUntilADelete() {
        for (half in listOf("a.wav", "a.json")) for (dir in listOf(earlier, folder)) {
            leave(dir, half, "half")
            startTheProcess()
            assertEquals(half, 0, store().takeCount())
            assertEquals(half, ExportOutcome.Empty, Export(app.wiring.storage).run())
            assertEquals(half, mapOf(half to "half"), contents(folder))
            assertTrue(half, store().keepsFiles())
            assertTrue(half, store().deleteCollectedTakes())
            assertFalse(half, store().keepsFiles())
        }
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
