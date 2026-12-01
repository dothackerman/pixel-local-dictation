package ch.og.dictation

import ch.og.dictation.audio.Recorder
import ch.og.dictation.recognition.Engine
import ch.og.dictation.storage.Storage
import android.content.Context

class Wiring private constructor(
    val recorderFactory: () -> Recorder,
    val storage: Storage,
    private val engineSource: EngineSource,
) {
    private class EngineSource(val engine: Lazy<Engine>, val forStorage: ((Storage) -> Engine)?)

    val engine: Engine get() = engineSource.engine.value

    fun with(
        recorderFactory: () -> Recorder = this.recorderFactory,
        storage: Storage = this.storage,
        engine: Engine? = null,
    ): Wiring {
        val factory = engineSource.forStorage
        val source = when {
            engine != null -> EngineSource(lazyOf(engine), null)
            factory != null && storage !== this.storage -> EngineSource(lazy { factory(storage) }, factory)
            else -> engineSource
        }
        return Wiring(recorderFactory, storage, source)
    }

    companion object {
        fun forApp(context: Context): Wiring {
            val app = context.applicationContext
            val storage = Storage.forApp(app)
            val engineFor = { on: Storage -> Engine.forApp(app, on) }
            return Wiring(::Recorder, storage, EngineSource(lazy { engineFor(storage) }, engineFor))
        }
    }
}

val Context.wiring: Wiring
    get() = (applicationContext as? DictationApplication ?: error("not the dictation application")).wiring

class WiringOverride internal constructor(private val app: DictationApplication) : AutoCloseable {
    private val original = app.wiring

    fun set(change: (Wiring) -> Wiring) { app.replaceWiring(change(app.wiring)) }

    override fun close() { app.replaceWiring(original) }
}

fun Context.overrideWiring(change: (Wiring) -> Wiring = { it }): WiringOverride {
    val app = applicationContext as? DictationApplication ?: error("not the dictation application")
    return WiringOverride(app).also { it.set(change) }
}
