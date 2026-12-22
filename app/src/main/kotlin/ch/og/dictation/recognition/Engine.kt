package ch.og.dictation.recognition

import ch.og.dictation.R
import ch.og.dictation.dictionary.DictionarySnapshot
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.storage.Storage
import ch.og.dictation.take.TakeSession
import android.content.Context
import android.util.Log
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

private const val TAG = "Recognizer"
private const val ASSET_MODEL = "parakeet-v3"

class Engine(
    private val dictionaryStoreOf: () -> DictionaryStore,
    private val receiptsEnabled: () -> Boolean,
    private val runtimes: Runtimes,
) {
    interface Runtimes {
        fun build(dictionary: DictionarySnapshot): Pair<DictationRuntime, ProvisionalBaseline?>
        fun requireAvailable(staged: DictionarySnapshot)
        val modelLoads: Int
    }

    private var runtime: DictationRuntime? = null
    private var baseline: ProvisionalBaseline? = null
    private var receipts = false
    @Volatile var modelReadyNs: Long? = null
        private set

    private val dictionaryQueue: ExecutorService by lazy { Executors.newSingleThreadExecutor { Thread(it, "dictionary") } }
    internal val dictionaryModelLoads: Int get() = runtimes.modelLoads

    fun dictionaryStore(): DictionaryStore = dictionaryStoreOf()

    @Synchronized fun runtime(): DictationRuntime {
        runtime?.let { return it }
        receipts = receiptsEnabled()
        val (created, normal) = runtimes.build(dictionaryStore().read())
        baseline = normal
        runtime = created
        return created
    }

    fun saveDictionary(expected: DictionarySnapshot, entries: List<String>): CompletableFuture<DictionarySnapshot> =
        CompletableFuture.supplyAsync({
            val store = dictionaryStore()
            val staged = store.prepare(entries)
            if (staged.sha256 == expected.sha256) return@supplyAsync expected
            synchronized(this) {
                if (runtime == null) {
                    runtimes.requireAvailable(staged)
                    store.commit(staged, expected)
                    return@supplyAsync staged
                }
            }
            val (prepared, normal) = runtimes.build(staged)
            try {
                prepared.warmUp().join()
                synchronized(this) {
                    store.commit(staged, expected)
                    val previous = runtime
                    runtime = prepared
                    baseline = normal
                    modelReadyNs = System.nanoTime()
                    previous?.retire()
                }
            } catch (failure: Throwable) {
                prepared.retire()
                throw failure
            }
            staged
        }, dictionaryQueue)

    @Synchronized fun liveReceipt(): org.json.JSONObject? = if (receipts) baseline?.let { labelled(it, checkNotNull(runtime)) } else null

    private fun labelled(identity: ProvisionalBaseline, opened: DictationRuntime) = identity.receipt().put("recognizer", opened.label)

    @Synchronized fun openTake(open: (DictationRuntime, () -> org.json.JSONObject?) -> TakeSession): TakeSession {
        val current = runtime()
        val selected = baseline?.takeIf { receipts }
        return open(current) { selected?.let { labelled(it, current) } }
    }

    fun warmUp(): CompletableFuture<Unit> {
        val ready = try { runtime().warmUp() }
            catch (failure: Exception) { CompletableFuture.failedFuture<Unit>(failure) }
        return ready.whenComplete { _, failure ->
            if (failure != null) Log.e(TAG, "model load failed", failure)
            else if (modelReadyNs == null) modelReadyNs = System.nanoTime()
        }
    }

    companion object {
        fun forApp(context: Context, storage: Storage): Engine {
            val app = context.applicationContext
            val runtimes = AppRuntimes(app, storage.labFolder)
            return Engine({ DictionaryStore(storage.dictionaryRoot, runtimes.provisionedDictionary()) }, { app.resources.getBoolean(R.bool.benchmark_receipts) }, runtimes)
        }

        fun prepared(runtime: DictationRuntime): Engine = Engine({ error("prepared engine has no dictionary") }, { false },
            object : Runtimes {
                override fun build(dictionary: DictionarySnapshot) = runtime to null
                override fun requireAvailable(staged: DictionarySnapshot) = error("prepared engine has no dictionary")
                override val modelLoads = 0
            }).also { it.runtime = runtime }
    }
}

private class AppRuntimes(private val app: Context, private val labFolder: File) : Engine.Runtimes {
    private val decodeQueue: ExecutorService = Executors.newSingleThreadExecutor { Thread(it, "decode") }
    private val dictionaryModels = DictionaryModelLeases()
    override val modelLoads: Int get() = dictionaryModels.loads

    private fun acceptance() =
        org.json.JSONObject(app.resources.openRawResource(R.raw.candidate_a).bufferedReader().use { it.readText() })

    fun provisionedDictionary() =
        File(labFolder, acceptance().getJSONObject("variant").getJSONObject("hotwords").getString("file"))

    override fun requireAvailable(staged: DictionarySnapshot) =
        requireNotNull(ProvisionalBaseline.load(labFolder, acceptance(), staged)).requireAvailable()

    override fun build(dictionary: DictionarySnapshot): Pair<DictationRuntime, ProvisionalBaseline?> {
        val normal = ProvisionalBaseline.load(labFolder, acceptance(), dictionary)
            ?: return ModelFiles.asset(app, ASSET_MODEL).let { files ->
                Pipeline.runtime(Variant.HISTORICAL_INT8, files, files, decodeQueue, written = WrittenForm::of) } to null
        return DictationRuntime(normal.variant, decodeQueue, {
            val lease = dictionaryModels.acquire(normal, dictionary, File(app.applicationInfo.sourceDir)) {
                SherpaRecognizer.parakeet(normal.variant, ModelFiles.dir(normal.modelDirectory), perStreamDictionary = true)
            }
            if (normal.variant.post.swissSs) SwissSpelling(lease) else lease
        }, { VadSegmenter(normal.variant, ModelFiles.dir(labFolder)) }, WrittenForm::of, Pipeline::release) to normal
    }
}
