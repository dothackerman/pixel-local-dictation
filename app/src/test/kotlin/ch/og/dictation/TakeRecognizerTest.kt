package ch.og.dictation

import ch.og.dictation.audio.MicrophoneOwner
import ch.og.dictation.audio.Recorder
import ch.og.dictation.audio.RecordingFeedback
import ch.og.dictation.diagnostics.LiveReceipt
import ch.og.dictation.diagnostics.RotationEvent
import ch.og.dictation.dictionary.DictionarySnapshot
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.history.HistoryStore
import ch.og.dictation.recognition.DictationRuntime
import ch.og.dictation.recognition.Engine
import ch.og.dictation.recognition.ProvisionalBaseline
import ch.og.dictation.recognition.Recognizer
import ch.og.dictation.recognition.Variant
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.take.FreeMicrophoneOwner
import ch.og.dictation.take.OpenedTake
import ch.og.dictation.take.TakeOutput
import ch.og.dictation.take.TakeReceipt
import ch.og.dictation.take.TakeResult
import ch.og.dictation.take.TakeStart
import ch.og.dictation.take.TakeTrace
import ch.og.dictation.take.TimelineObserver
import ch.og.dictation.take.awaitTake
import ch.og.dictation.take.passThroughSegments
import java.io.File
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class TakeRecognizerTest {
    @get:Rule val folder = TemporaryFolder()
    @get:Rule val owner = FreeMicrophoneOwner()
    private val microphones = mutableListOf<FakeMicrophone>()
    private val direct = Executor { it.run() }

    @After fun freeMicrophone() = owner.free(microphones) { done -> awaitTake(condition = done) }

    private fun runtime(variant: Variant) = DictationRuntime(variant, direct, { Recognizer { "" } }, passThroughSegments())

    private fun open(engine: Engine): OpenedTake {
        val microphone = FakeMicrophone().also { microphones += it }
        val start = TakeStart(object : TakeOutput {
            override fun preview(text: String) {}
            override fun commit(text: String) = true
            override fun returnToKeyboard() = true
            override fun finished(result: TakeResult, pcm: ByteArray) {}
        }, object : TakeTrace {
            override val collectsTake = false
            override fun event(event: RotationEvent) {}
            override fun captureStarted() {}
            override val observer: TimelineObserver? = null
            override fun finished(result: TakeResult, receipt: TakeReceipt) {}
        }, RecordingFeedback(), {}, {}, direct, false, {})
        return openTake(start, Recorder { microphone }, engine, { HistoryStore(File(folder.root, "history")) }, direct, { _, _ -> }, { _, _, _ -> })
    }

    private fun recognizerOfATake(engine: Engine): String? {
        val take = open(engine)
        take.session.cancel()
        awaitTake { !MicrophoneOwner.state().occupied }
        return take.receipt.recognizerLabel
    }

    @Test fun aTakeKeepsItsLabelWhenADictionaryRefreshSwapsTheRuntime() {
        val variants = ArrayDeque(listOf(Variant.HISTORICAL_INT8, Variant(model = "refreshed")))
        val lab = folder.newFolder("lab").also { File(it, "issue11-dictionary.txt").writeText("Original\n") }
        val manifest = JSONObject(File("src/main/res/raw/candidate_a.json").readText())
        val baseline = requireNotNull(ProvisionalBaseline.load(lab, manifest))
        val runtimes = object : Engine.Runtimes {
            override fun build(dictionary: DictionarySnapshot) = runtime(variants.removeFirst()) to baseline
            override fun requireAvailable(staged: DictionarySnapshot) {}
            override val modelLoads = 0
        }
        val store = DictionaryStore(File(folder.root, "dictionary"), File(folder.root, "provisioned.txt").apply { writeText("Original\n") })
        val engine = Engine({ store }, { true }, runtimes)

        val started = open(engine)
        engine.saveDictionary(store.read(), listOf("Changed")).get(10, TimeUnit.SECONDS)
        started.session.cancel()
        awaitTake { !MicrophoneOwner.state().occupied }

        assertEquals("parakeet-v3-matmul8 family=parakeet decoding=greedy_search beam=none dictionary=none sherpa-onnx-1.13.8 fingerprint=56811e53",
            started.receipt.recognizerLabel)
        assertEquals("its live receipt says the same", started.receipt.recognizerLabel,
            (started.receipt as LiveReceipt).read()!!.json().getString("recognizer"))
        assertEquals("refreshed family=parakeet decoding=greedy_search beam=none dictionary=none sherpa-onnx-1.13.8 fingerprint=487a7e18",
            recognizerOfATake(engine))
    }

    @Test fun aTakeNamesTheVariantOfTheRuntimeItOpened() {
        val historical = Engine.prepared(runtime(Variant.HISTORICAL_INT8))
        val beam = Engine.prepared(runtime(Variant(model = "parakeet-v3-fp32",
            decoding = Variant.Decoding("modified_beam_search", 8), hotwords = Variant.Hotwords("terms.txt", 1.5f))))

        val greedyLabel = "parakeet-v3-matmul8 family=parakeet decoding=greedy_search beam=none dictionary=none sherpa-onnx-1.13.8 fingerprint=56811e53"
        assertEquals(greedyLabel, recognizerOfATake(historical))
        assertEquals("parakeet-v3-fp32 family=parakeet decoding=modified_beam_search beam=8 dictionary=1.5 sherpa-onnx-1.13.8 fingerprint=d1f90b5a",
            recognizerOfATake(beam))
        assertEquals("the same variant, the same label in the next take", greedyLabel, recognizerOfATake(historical))
    }
}
