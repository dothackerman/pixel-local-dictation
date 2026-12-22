package ch.og.dictation.recognition

import ch.og.dictation.asSynthetic
import ch.og.dictation.candidateAManifest
import ch.og.dictation.dictionary.DictionaryModelUnavailable
import ch.og.dictation.wiring
import java.io.File
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class ManifestWithoutDictionaryTest {
    private val app get() = RuntimeEnvironment.getApplication()

    private fun greedy() = JSONObject(candidateAManifest()).asSynthetic().apply {
        getJSONObject("artifacts").remove("issue11-dictionary.txt")
        remove("dictionary_sha256")
        getJSONObject("variant").getJSONObject("decoding").put("method", "greedy_search")
        getJSONObject("variant").getJSONObject("hotwords").put("file", "")
    }

    @Test fun itRunsAndAcceptsNoDictionaryChangeBecauseNoneWouldApply() {
        val manifest = greedy()
        for (path in manifest.getJSONObject("artifacts").keys()) {
            File(app.wiring.storage.labFolder, path).apply { parentFile!!.mkdirs(); writeText("availability fixture") }
        }
        val cold = Engine.forApp(app, app.wiring.storage) { manifest.toString() }
        val warm = Engine.forApp(app, app.wiring.storage) { manifest.toString() }
        warm.runtime()
        assertEquals("synthetic", warm.liveReceipt()!!.getString("baseline"))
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
