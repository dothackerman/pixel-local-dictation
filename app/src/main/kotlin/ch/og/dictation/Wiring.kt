package ch.og.dictation

import ch.og.dictation.audio.Recorder
import ch.og.dictation.recognition.Engine
import ch.og.dictation.storage.Storage
import android.content.Context

/**
 * Wiring: what this process's parts are built from, one immutable value per process, held by
 * [DictationApplication] and reached through [Context.wiring]. Read it at each use; a take
 * captures it once, so its storage cannot change mid-take. Tests replace it only through
 * [WiringOverride], which derives from the current value and always restores it.
 */
class Wiring private constructor(
    /** A fresh platform recorder per take. */
    val recorderFactory: () -> Recorder,
    /** Where this build keeps each kind of data. */
    val storage: Storage,
    private val engineSource: EngineSource,
) {
    /** The engine, created on first use, and how the app builds one on a storage (null: a test gave it). */
    private class EngineSource(val engine: Lazy<Engine>, val forStorage: ((Storage) -> Engine)?)

    /** Created once, on first use: editing Settings or the Dictionary never loads speech recognition. */
    val engine: Engine get() = engineSource.engine.value

    /**
     * A derived value; unchanged parts are shared. A new [storage] gets a new app engine, created on
     * first use, so its Dictionary and lab folder are that storage's; an engine a test gave is kept.
     */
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

/** This process's [Wiring]. */
val Context.wiring: Wiring
    get() = (applicationContext as? DictationApplication ?: error("not the dictation application")).wiring

/** Test-only scoped replacement of this process's [Wiring]; [close] restores the value it started from. */
class WiringOverride internal constructor(private val app: DictationApplication) : AutoCloseable {
    private val original = app.wiring

    /** Replaces the current value by one derived from it. */
    fun set(change: (Wiring) -> Wiring) { app.replaceWiring(change(app.wiring)) }

    override fun close() { app.replaceWiring(original) }
}

/** Starts a scoped replacement derived from the current [Wiring]. */
fun Context.overrideWiring(change: (Wiring) -> Wiring = { it }): WiringOverride {
    val app = applicationContext as? DictationApplication ?: error("not the dictation application")
    return WiringOverride(app).also { it.set(change) }
}
