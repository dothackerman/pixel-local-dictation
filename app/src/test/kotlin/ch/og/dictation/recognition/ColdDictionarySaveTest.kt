package ch.og.dictation.recognition

import ch.og.dictation.wiring
import ch.og.dictation.candidateAManifest
import ch.og.dictation.overrideWiring
import ch.og.dictation.WiringOverride
import ch.og.dictation.dictionary.DictionaryModelUnavailable
import android.app.Application
import java.io.File
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class ColdDictionarySaveTest {
    private lateinit var scope: WiringOverride

    @Before fun releaseRunsCandidateA() {
        val app = RuntimeEnvironment.getApplication()
        scope = app.overrideWiring { it.with(engine = Engine.forApp(app, it.storage) { candidateAManifest() }) }
    }

    @After fun restoreWiring() { scope.close() }

    @Test fun missingProvisioningRejectsColdEditAndPreservesWorkingFallback() {
        val app: Application = RuntimeEnvironment.getApplication()
        val store = app.wiring.engine.dictionaryStore()
        val original = store.read()
        val manifest = JSONObject(candidateAManifest())
        val lab = File(app.filesDir, "lab")
        assertNull(ProvisionalBaseline.load(lab, manifest, original))

        assertThrows(ExecutionException::class.java) {
            app.wiring.engine.saveDictionary(original, listOf("Bärlauch")).get(5, TimeUnit.SECONDS)
        }

        assertEquals(original, store.read())
        assertFalse(File(app.wiring.storage.dictionaryRoot, "current.json").exists())
        assertNull(ProvisionalBaseline.load(lab, manifest, store.read()))
        assertEquals(0, app.wiring.engine.dictionaryModelLoads)
    }

    @Test fun coldSaveRequiresEveryProvisionedArtifactButDoesNotLoadOrHashModels() {
        val app: Application = RuntimeEnvironment.getApplication()
        val manifest = JSONObject(candidateAManifest())
        val artifacts = manifest.getJSONObject("artifacts").keys().asSequence().map { path ->
            File(app.filesDir, "lab/$path").apply {
                parentFile!!.mkdirs()
                writeText(if (path == manifest.getJSONObject("variant").getJSONObject("hotwords").getString("file")) "Original\n" else "availability fixture")
            }
        }.toList()
        val store = app.wiring.engine.dictionaryStore()
        val original = store.read()
        for (artifact in artifacts) {
            val bytes = artifact.readBytes()
            artifact.delete()
            val failure = assertThrows(ExecutionException::class.java) {
                app.wiring.engine.saveDictionary(original, listOf("New term")).get(5, TimeUnit.SECONDS)
            }
            assertTrue(failure.cause is DictionaryModelUnavailable)
            assertFalse(File(app.wiring.storage.dictionaryRoot, "current.json").exists())
            artifact.writeBytes(bytes)
        }
        val saved = app.wiring.engine.saveDictionary(original, listOf("New term")).get(5, TimeUnit.SECONDS)
        assertEquals(saved, store.read())
        val empty = app.wiring.engine.saveDictionary(saved, emptyList()).get(5, TimeUnit.SECONDS)
        assertTrue(empty.edited)
        assertTrue(store.read().entries.isEmpty())
        assertNotNull(ProvisionalBaseline.load(File(app.filesDir, "lab"), manifest, empty))
        assertEquals(0, app.wiring.engine.dictionaryModelLoads)
    }

}
