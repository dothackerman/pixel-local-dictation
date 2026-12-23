package ch.og.dictation.collectedtake

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectedTakeStoreTest {
    private val record = JSONObject().put("take.configuration", JSONObject.NULL).put("take.outcome", "stop")

    @Test fun wavHeaderDescribes16kMonoPcm() {
        val pcm = ByteArray(32_000) { it.toByte() }
        val wav = CollectedTakeStore.wav(pcm, 16_000)
        val b = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals("RIFF", String(wav, 0, 4)); assertEquals(36 + pcm.size, b.getInt(4))
        assertEquals("WAVEfmt ", String(wav, 8, 8)); assertEquals(16, b.getInt(16))
        assertEquals(1, b.getShort(20).toInt()); assertEquals(1, b.getShort(22).toInt())
        assertEquals(16_000, b.getInt(24)); assertEquals(32_000, b.getInt(28))
        assertEquals(2, b.getShort(32).toInt()); assertEquals(16, b.getShort(34).toInt())
        assertEquals("data", String(wav, 36, 4)); assertEquals(pcm.size, b.getInt(40))
        assertArrayEquals(pcm, wav.copyOfRange(44, wav.size))
    }

    @Test fun saveCountDelete() {
        val dir = File(Files.createTempDirectory("collected").toFile(), "benchmark")
        val store = CollectedTakeStore(dir, savesRecordings = true)
        assertEquals(0, store.takeCount()); assertTrue(store.deleteAll())
        store.save(ByteArray(4), "one", record, "a")
        store.save(ByteArray(4), "two", record, "b")
        assertEquals(2, store.takeCount())
        assertEquals(48L, File(dir, "a.wav").length())
        val sidecar = JSONObject(File(dir, "a.json").readText())
        assertEquals("one", sidecar.getString("text"))
        assertTrue("no configuration is unknown, never a guess", sidecar.isNull("configuration"))
        assertEquals("stop", sidecar.getJSONObject("takeRecord").getString("take.outcome"))
        assertTrue(store.deleteAll())
        assertFalse(dir.exists()); assertEquals(0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    private fun folder() = File(Files.createTempDirectory("collected").toFile(), "benchmark")

    private fun names(dir: File) = dir.list().orEmpty().sorted()

    private fun obstruct(dir: File, name: String) {
        File(dir, name).mkdirs()
        File(dir, "$name/occupant").writeText("")
    }

    @Test fun aSaveWhoseSidecarCannotBePutInPlaceLeavesNoAudio() {
        val dir = folder()
        obstruct(dir, "a.json")
        val store = CollectedTakeStore(dir, savesRecordings = true)
        assertTrue(runCatching { store.save(ByteArray(4), "one", record, "a") }.isFailure)
        assertFalse(File(dir, "a.wav").exists())
        assertEquals(0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun theSidecarIsPutInPlaceBeforeTheAudio() {
        val dir = folder()
        obstruct(dir, "a.wav")
        val store = CollectedTakeStore(dir, savesRecordings = true)
        assertTrue(runCatching { store.save(ByteArray(4), "one", record, "a") }.isFailure)
        assertEquals("one", JSONObject(File(dir, "a.json").readText()).getString("text"))
        assertEquals("a sidecar without its audio is no Collected take", 0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun onlyACompletePairCounts() {
        val dir = folder()
        val store = CollectedTakeStore(dir, savesRecordings = true)
        store.save(ByteArray(4), "one", record, "a")
        File(dir, "b.wav").writeBytes(ByteArray(4))
        File(dir, "c.json").writeText("{}")
        assertEquals(1, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun theNextSaveRemovesWhatABrokenSaveLeft() {
        val dir = folder()
        val store = CollectedTakeStore(dir, savesRecordings = true)
        store.save(ByteArray(4), "one", record, "a")
        for (name in listOf("c.json", "d.wav.part", "d.json.part", "notes.txt")) File(dir, name).writeText("left")
        store.save(ByteArray(4), "two", record, "e")
        assertEquals(listOf("a.json", "a.wav", "e.json", "e.wav", "notes.txt"), names(dir))
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aSaveNeverDeletesAudioWithoutASidecar() {
        val dir = folder()
        dir.mkdirs()
        File(dir, "earlier.wav").writeText("audio of an earlier build")
        val store = CollectedTakeStore(dir, savesRecordings = true)
        store.save(ByteArray(4), "one", record, "a")
        assertEquals("audio of an earlier build", File(dir, "earlier.wav").readText())
        assertEquals(1, store.takeCount())
        assertTrue(store.deleteAll())
        assertFalse(dir.exists())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aBuildThatSavesNoRecordingsWritesNone() {
        val dir = File(Files.createTempDirectory("collected-release").toFile(), "benchmark")
        val store = CollectedTakeStore(dir, savesRecordings = false)
        assertTrue(runCatching { store.save(ByteArray(4), "words", record) }.isFailure)
        assertFalse(dir.exists())
        dir.parentFile?.deleteRecursively()
    }
}
