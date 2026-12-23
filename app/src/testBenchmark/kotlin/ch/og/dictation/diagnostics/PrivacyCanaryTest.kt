package ch.og.dictation.diagnostics

import ch.og.dictation.R
import ch.og.dictation.TakeBench
import ch.og.dictation.dictionary.DictionarySnapshot
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.probe.EditorProbeActivity
import ch.og.dictation.recognition.ArtifactFiles
import ch.og.dictation.recognition.DictationRuntime
import ch.og.dictation.recognition.Engine
import ch.og.dictation.recognition.ProvisionalBaseline
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.wiring
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.time.Duration
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowChoreographer
import org.robolectric.shadows.ShadowLog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class PrivacyCanaryTest {
    private val said = "Quittenmarker"
    private val listed = "Zwetschgenmarker"
    private val editorPackage = "ch.holundermarker.editor"
    private val root = Files.createTempDirectory("privacy-canary").toFile()
    private var recognizerFails = false
    private lateinit var bench: TakeBench

    @Before fun openBench() {
        ShadowLog.reset()
        bench = TakeBench(recognize = { if (recognizerFails) error("could not decode $said $listed") else said },
            perTakeMicrophones = true)
    }

    @After fun closeBench() {
        RotationTrace.abortProbe()
        bench.close()
        root.deleteRecursively()
    }

    private fun dictionary(): DictionaryStore {
        val provisioned = File(root, "issue11-dictionary.txt").apply { writeText("Original\n") }
        val store = DictionaryStore(File(root, "user"), provisioned)
        store.commit(store.prepare(listOf(listed)), store.read())
        return store
    }

    private fun baseline(dictionary: DictionarySnapshot): ProvisionalBaseline {
        val manifest = JSONObject(File("src/main/res/raw/candidate_a.json").readText())
        val artifacts = manifest.getJSONObject("artifacts")
        for (path in artifacts.keys()) {
            val file = File(root, path)
            file.parentFile!!.mkdirs()
            if (path != "issue11-dictionary.txt") file.writeText("synthetic artifact")
            artifacts.put(path, ArtifactFiles.hash(file))
        }
        manifest.put("dictionary_sha256", artifacts.getString("issue11-dictionary.txt"))
        return ProvisionalBaseline.load(root, manifest, dictionary)!!
    }

    private fun useEngine(build: (DictionarySnapshot) -> Pair<DictationRuntime, ProvisionalBaseline?>) {
        val store = dictionary()
        val runtimes = object : Engine.Runtimes {
            override fun build(dictionary: DictionarySnapshot) = build(dictionary)
            override fun requireAvailable(staged: DictionarySnapshot) {}
            override val modelLoads = 0
        }
        bench.wiring.set { it.with(engine = Engine({ store }, { true }, runtimes)) }
    }

    private fun labFiles() = bench.app.wiring.storage.labFolder.walkTopDown().filter { it.isFile }.toList()

    private fun awaitRows(name: String, holding: String) = bench.await {
        labFiles().any { it.name == name && holding in it.readText() }
    }

    private fun logged() = ShadowLog.getLogs().joinToString("\n") {
        listOfNotNull(it.tag, it.msg, it.throwable?.stackTraceToString()).joinToString(" ")
    }

    private fun assertNoMarker(where: String, text: String) {
        for (marker in listOf(said, listed, editorPackage, "marker")) {
            assertTrue("$where holds $marker:\n${text.lines().filter { marker in it }.take(3)}", marker !in text)
        }
    }

    private fun take(input: FakeMicrophone, number: Int) {
        bench.feed(input, 1000, number)
        bench.decode.drain()
        bench.press(R.id.microphone)
        bench.finish()
        bench.settleHistory()
    }

    @Test fun aTakesWordsAndTheDictionaryReachNoLogAndNoTrace() {
        var used: DictionarySnapshot? = null
        useEngine { snapshot -> used = snapshot; bench.runtime to baseline(snapshot) }
        RotationTrace.beginProbe("demo52-hidden", recordRecognition = true)
        val first = FakeMicrophone()
        val second = FakeMicrophone()
        bench.plug(first, second)
        bench.open(bench.editor(pkg = editorPackage))
        take(first, 1)
        recognizerFails = true
        bench.press(R.id.microphone)
        take(second, 2)
        awaitRows("live-results.jsonl", "FAILED")
        awaitRows("recovery-timing.jsonl", "takeEnded")
        RotationTrace.abortProbe()

        assertEquals("the take's words were inserted", listOf(said), bench.firstField.values.single().inserted)
        assertEquals("the take ran with the Dictionary", listOf(listed), used!!.entries)
        val files = labFiles().associate { it.name to it.readText() }
        assertTrue(files.keys.toString(), files.keys.containsAll(
            listOf("rotation-probe.jsonl", "startup.jsonl", "live-results.jsonl", "recovery-timing.jsonl")))
        assertTrue("the receipts identify the Dictionary", used!!.sha256 in files.getValue("live-results.jsonl"))
        assertTrue("CHUNK_RECOGNIZED" in files.getValue("rotation-probe.jsonl"))
        files.forEach { (name, text) -> assertNoMarker(name, text) }
        assertTrue(logged(), "RECORDING_STARTED" in logged() && "TAKE_FAILED" in logged())
        assertNoMarker("the log", logged())
    }

    @Test fun theEditorProbeWritesNoWordOfTheEditorItMeasures() {
        ShadowChoreographer.setPaused(true)
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
        val probe = Robolectric.buildActivity(EditorProbeActivity::class.java).setup()
        val activity = probe.get()
        fun views(view: View): Sequence<View> =
            sequenceOf(view) + if (view is ViewGroup) (0 until view.childCount).asSequence().flatMap { views(view.getChildAt(it)) } else emptySequence()
        val editor = views(activity.window.decorView).filterIsInstance<EditText>().single()
        editor.setText("$said $listed")
        repeat(20) { shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(16)) }
        probe.pause().stop().destroy()

        val receipt = activity.receipt.get(5, TimeUnit.SECONDS)
        assertEquals("destroyed", receipt.reason)
        assertTrue("the editor was measured", receipt.geometryRows > 0)
        val rows = labFiles().single { it.name == "editor-geometry.jsonl" }.readText()
        assertEquals(listOf("start", "geometry", "end"),
            rows.lines().filter { it.isNotBlank() }.map { JSONObject(it).getString("phase") }.distinct())
        assertNoMarker("editor-geometry.jsonl", rows)
        assertNoMarker("the log", logged())
    }

    @Test fun anUncaughtExceptionLogsItsClassesAndFramesAndNoWordOfItsMessage() {
        val failure = IllegalStateException("could not insert $said $listed", IOException("editor $editorPackage"))
        Thread { throw failure }.apply { start(); join() }
        assertTrue(logged(), "java.lang.IllegalStateException" in logged() && "Caused by: java.io.IOException" in logged())
        assertTrue(logged(), "\tat ch.og.dictation.diagnostics.PrivacyCanaryTest." in logged())
        assertNoMarker("the log", logged())
    }

    @Test fun aModelThatFailsToLoadLogsNoWordOfItsMessage() {
        useEngine { throw IllegalStateException("cannot load with $listed $said") }
        bench.open(bench.editor(pkg = editorPackage))
        bench.finish()
        assertTrue(logged(), "MODEL_LOAD_FAILED" in logged() && "java.lang.IllegalStateException" in logged())
        assertNoMarker("the log", logged())
    }
}