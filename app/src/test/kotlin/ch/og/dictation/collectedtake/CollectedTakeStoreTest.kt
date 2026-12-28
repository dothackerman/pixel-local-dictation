package ch.og.dictation.collectedtake

import ch.og.dictation.storage.Preferences
import ch.og.dictation.storage.Storage
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectedTakeStoreTest {
    private val record = JSONObject().put("take.configuration", JSONObject.NULL).put("take.outcome", "stop")

    private fun countsBeside(dir: File) = Storage.under(dir.parentFile!!).collectionState

    private fun store(dir: File, counts: Preferences = countsBeside(dir)) = CollectedTakeStore(dir, counts, { File(dir.parentFile, "export") })

    private fun spoken(language: String?) =
        JSONObject().put("take.configuration", JSONObject.NULL).put("language", language ?: JSONObject.NULL)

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
        assertTrue(store(dir).deleteCollectedTakes())
        val store = store(dir)
        assertEquals(0, store.takeCount())
        store.save(ByteArray(4), "one", record, "a")
        store.save(ByteArray(4), "two", record, "b")
        assertEquals(2, store.takeCount())
        assertEquals(48L, File(dir, "a.wav").length())
        val sidecar = JSONObject(File(dir, "a.json").readText())
        assertEquals("one", sidecar.getString("text"))
        assertTrue("no configuration is unknown, never a guess", sidecar.isNull("configuration"))
        assertEquals("stop", sidecar.getJSONObject("takeRecord").getString("take.outcome"))
        assertTrue(store.deleteCollectedTakes())
        assertFalse(dir.exists()); assertEquals(0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aTakeThatStartedBeforeADeleteIsNotSavedAfterIt() {
        val dir = folder()
        val running = store(dir)
        assertTrue(store(dir).deleteCollectedTakes())
        assertNull(running.save(ByteArray(4), "one", spoken("de"), "a"))
        assertEquals(emptyList<String>(), names(dir))
        assertEquals(listOf(0, 0, 0), running.fills())
        assertEquals("a take that starts after it is saved", "b", store(dir).save(ByteArray(4), "two", spoken("de"), "b"))
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aFillLevelThatCannotBeResetFailsTheDeleteAndStaysAboveTheFiles() {
        val dir = folder()
        val stored = countsBeside(dir)
        var writable = true
        val counts = object : Preferences by stored {
            override fun setNumber(key: String, value: Int) = writable && stored.setNumber(key, value)
        }
        store(dir, counts).save(ByteArray(4), "one", spoken("de"), "a")
        writable = false
        assertFalse(store(dir, counts).deleteCollectedTakes())
        assertFalse(dir.exists())
        assertEquals(listOf(1, 0, 0), store(dir, counts).fills())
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
        val store = store(dir)
        assertTrue(runCatching { store.save(ByteArray(4), "one", record, "a") }.isFailure)
        assertFalse(File(dir, "a.wav").exists())
        assertEquals(0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun theSidecarIsPutInPlaceBeforeTheAudio() {
        val dir = folder()
        obstruct(dir, "a.wav")
        val store = store(dir)
        assertTrue(runCatching { store.save(ByteArray(4), "one", record, "a") }.isFailure)
        assertEquals("one", JSONObject(File(dir, "a.json").readText()).getString("text"))
        assertEquals("a sidecar without its audio is no Collected take", 0, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun onlyACompletePairCounts() {
        val dir = folder()
        val store = store(dir)
        store.save(ByteArray(4), "one", record, "a")
        File(dir, "b.wav").writeBytes(ByteArray(4))
        File(dir, "c.json").writeText("{}")
        assertEquals(1, store.takeCount())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun theNextSaveRemovesWhatABrokenSaveLeft() {
        val dir = folder()
        val store = store(dir)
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
        val store = store(dir)
        store.save(ByteArray(4), "one", record, "a")
        assertEquals("audio of an earlier build", File(dir, "earlier.wav").readText())
        assertEquals(1, store.takeCount())
        assertTrue(store.deleteCollectedTakes())
        assertFalse(dir.exists())
        dir.parentFile?.deleteRecursively()
    }

    private fun CollectedTakeStore.fills() = CollectionGroup.entries.map { fill(it) }

    @Test fun eachTakeCountsForTheGroupOfItsRecordsLanguage() {
        val dir = folder()
        val store = store(dir)
        assertEquals(listOf("GERMAN", "ENGLISH", "UNCLEAR"), CollectionGroup.entries.map { it.name })
        store.save(ByteArray(4), "one", spoken("de"), "a")
        store.save(ByteArray(4), "two", spoken("en"), "b")
        store.save(ByteArray(4), "three", spoken("en"), "c")
        store.save(ByteArray(4), "four", spoken(null), "d")
        store.save(ByteArray(4), "five", JSONObject().put("take.configuration", JSONObject.NULL), "e")
        store.save(ByteArray(4), "six", spoken("fr"), "f")
        assertEquals(listOf(1, 2, 3), store(dir).fills())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aFullGroupTakesNoMoreAndReplacesNothing() {
        val dir = folder()
        val counts = countsBeside(dir)
        counts.setNumber("GERMAN", 299)
        val store = store(dir, counts)
        assertEquals("a", store.save(ByteArray(4), "one", spoken("de"), "a"))
        assertNull(store.save(ByteArray(4), "two", spoken("de"), "b"))
        assertEquals(listOf("a.json", "a.wav"), names(dir))
        assertEquals(300, store.fill(CollectionGroup.GERMAN))
        assertEquals("another group still takes", "c", store.save(ByteArray(4), "three", spoken("en"), "c"))
        assertFalse(store.full())
        counts.setNumber("ENGLISH", 300)
        counts.setNumber("UNCLEAR", 300)
        assertTrue(store.full())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun theFillLevelStaysWhenTheFilesLeaveAndDeletingResetsIt() {
        val dir = folder()
        val store = store(dir)
        store.save(ByteArray(4), "one", spoken("de"), "a")
        File(dir, "a.wav").delete()
        File(dir, "a.json").delete()
        assertEquals(listOf(1, 0, 0), store.fills())
        assertTrue(store.deleteCollectedTakes())
        assertEquals(listOf(0, 0, 0), store.fills())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aTakeIsCountedBeforeAnyOfItsFilesExists() {
        val dir = folder()
        val stored = countsBeside(dir)
        val filesWhenCounted = mutableListOf<List<String>>()
        val counts = object : Preferences by stored {
            override fun setNumber(key: String, value: Int): Boolean {
                filesWhenCounted += names(dir)
                return stored.setNumber(key, value)
            }
        }
        store(dir, counts).save(ByteArray(4), "one", spoken("de"), "a")
        assertEquals(listOf(emptyList<String>()), filesWhenCounted)
        dir.parentFile?.deleteRecursively()
    }

    @Test fun aSaveThatFailsDoesNotCount() {
        val dir = folder()
        obstruct(dir, "a.wav")
        val store = store(dir)
        assertTrue(runCatching { store.save(ByteArray(4), "one", spoken("de"), "a") }.isFailure)
        assertEquals(listOf(0, 0, 0), store.fills())
        dir.parentFile?.deleteRecursively()
    }

    @Test fun nothingIsWrittenWhenTheCountCannotBeStored() {
        val dir = folder()
        val counts = object : Preferences by countsBeside(dir) {
            override fun setNumber(key: String, value: Int) = false
        }
        assertTrue(runCatching { store(dir, counts).save(ByteArray(4), "one", spoken("de"), "a") }.isFailure)
        assertEquals(emptyList<String>(), names(dir))
        dir.parentFile?.deleteRecursively()
    }
}
