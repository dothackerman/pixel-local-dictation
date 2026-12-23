package ch.og.dictation.recognition

import ch.og.dictation.R
import ch.og.dictation.diagnostics.Diagnostics
import ch.og.dictation.diagnostics.LogEvent
import ch.og.dictation.dictionary.DictionaryModelUnavailable
import ch.og.dictation.dictionary.DictionarySnapshot
import ch.og.dictation.dictionary.DictionaryStore
import ch.og.dictation.storage.Storage
import ch.og.dictation.take.TakeSession
import android.content.Context
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import org.json.JSONException
import org.json.JSONObject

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
                if (normal?.variant?.isDictionary != true) throw DictionaryModelUnavailable()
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

    @Synchronized fun liveReceipt(): org.json.JSONObject? = if (receipts) baseline?.receipt()?.json() else null

    @Synchronized fun openTake(open: (DictationRuntime, () -> BaselineIdentity?) -> TakeSession): TakeSession {
        val current = runtime()
        val selected = baseline?.takeIf { receipts }
        return open(current) { selected?.receipt() }
    }

    fun warmUp(): CompletableFuture<Unit> {
        val ready = try { runtime().warmUp() }
            catch (failure: Exception) { CompletableFuture.failedFuture<Unit>(failure) }
        return ready.whenComplete { _, failure ->
            if (failure != null) Diagnostics.log(LogEvent.MODEL_LOAD_FAILED, failure = failure)
            else if (modelReadyNs == null) modelReadyNs = System.nanoTime()
        }
    }

    companion object {
        fun forApp(context: Context, storage: Storage, manifest: () -> String = {
            context.resources.openRawResource(R.raw.adopted_configuration).bufferedReader().use { it.readText() }
        }): Engine {
            val app = context.applicationContext
            val runtimes = AppRuntimes(app, storage.labFolder, manifest)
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

private class AppRuntimes(private val app: Context, private val labFolder: File, private val manifest: () -> String) :
    Engine.Runtimes {
    private val decodeQueue: ExecutorService = Executors.newSingleThreadExecutor { Thread(it, "decode") }
    private val dictionaryModels = DictionaryModelLeases()
    override val modelLoads: Int get() = dictionaryModels.loads

    private fun <T> usable(read: (JSONObject) -> T): T? = try {
        read(JSONObject(manifest()))
    } catch (failure: JSONException) {
        refused(failure)
    } catch (failure: IllegalArgumentException) {
        refused(failure)
    }

    private fun refused(failure: Exception): Nothing? {
        Diagnostics.log(LogEvent.MANIFEST_NOT_USABLE, failure = failure)
        return null
    }

    private fun adopted(dictionary: DictionarySnapshot) = usable { ProvisionalBaseline.load(labFolder, it, dictionary) }

    fun provisionedDictionary() = File(labFolder,
        usable { it.getJSONObject("variant").getJSONObject("hotwords").getString("file") }?.ifEmpty { null } ?: "dictionary.txt")

    override fun requireAvailable(staged: DictionarySnapshot) =
        (adopted(staged)?.takeIf { it.variant.isDictionary } ?: throw DictionaryModelUnavailable()).requireAvailable()

    override fun build(dictionary: DictionarySnapshot): Pair<DictationRuntime, ProvisionalBaseline?> {
        val normal = adopted(dictionary)
            ?: return ModelFiles.asset(app, ASSET_MODEL).let { files ->
                Pipeline.runtime(Variant.HISTORICAL_INT8, files, files, decodeQueue, written = WrittenForm::of) } to null
        return DictationRuntime(normal.variant, decodeQueue, {
            val lease = dictionaryModels.acquire(normal, dictionary, File(app.applicationInfo.sourceDir)) {
                SherpaRecognizer.parakeet(normal.variant, ModelFiles.dir(normal.modelDirectory), perStreamDictionary = normal.variant.isDictionary)
            }
            if (normal.variant.post.swissSs) SwissSpelling(lease) else lease
        }, { VadSegmenter(normal.variant, ModelFiles.dir(labFolder)) }, WrittenForm::of, Pipeline::release) to normal
    }
}
