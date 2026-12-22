package ch.og.dictation.recognition

import ch.og.dictation.R
import ch.og.dictation.dictionary.DictionaryModelUnavailable
import ch.og.dictation.wiring
import java.io.File
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class UnusableManifestTest {
    private val app get() = RuntimeEnvironment.getApplication()
    private val candidateA get() = app.resources.openRawResource(R.raw.candidate_a).bufferedReader().use { it.readText() }

    private fun engine(manifest: String) = Engine.forApp(app, app.wiring.storage) { manifest }

    @Before fun provisionTheTestedDictionary() {
        File(app.wiring.storage.labFolder, "issue11-dictionary.txt").apply { parentFile!!.mkdirs(); writeText("synthetic term\n") }
    }

    @Test fun aUsableManifestIsWhatReleaseRuns() {
        val engine = engine(candidateA)
        engine.runtime()
        assertEquals("candidate-a-stream-dictionary", engine.liveReceipt()!!.getString("baseline"))
    }

    @Test fun anUnusableManifestLeavesTheHistoricalControl() {
        val unknownSchema = JSONObject(candidateA).put("schema", 99).toString()
        val noDecision = JSONObject(candidateA).apply { remove("decision") }.toString()
        for (manifest in listOf("", "not a manifest", "{}", unknownSchema, noDecision)) {
            val engine = engine(manifest)
            engine.runtime()
            assertNull(manifest, engine.liveReceipt())
        }
    }

    @Test fun anUnusableManifestAcceptsNoDictionaryChange() {
        val cold = engine("{}")
        val warm = engine("{}").also { it.runtime() }
        for (engine in listOf(cold, warm)) {
            val original = engine.dictionaryStore().read()
            val failure = assertThrows(ExecutionException::class.java) {
                engine.saveDictionary(original, listOf("New term")).get(5, TimeUnit.SECONDS)
            }
            assertTrue(failure.cause.toString(), failure.cause is DictionaryModelUnavailable)
            assertEquals(original, engine.dictionaryStore().read())
        }
    }
}
