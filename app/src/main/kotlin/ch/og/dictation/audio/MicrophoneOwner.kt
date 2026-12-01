package ch.og.dictation.audio

import ch.og.dictation.take.MicrophoneState
import ch.og.dictation.take.TakeMicrophone

/** Real microphone ownership survives IME service replacement. */
object MicrophoneOwner : TakeMicrophone {
    private var owner: MicrophoneCapture? = null
    private var failed = false
    private var retry: (() -> Unit)? = null
    private var explicitStart = false
    private val listeners = mutableSetOf<(MicrophoneState) -> Unit>()

    override fun state(): MicrophoneState = synchronized(this) { MicrophoneState(owner != null, failed, explicitStart) }
    fun observe(listener: (MicrophoneState) -> Unit) { synchronized(this) { listeners.add(listener) }; listener(state()) }
    fun remove(listener: (MicrophoneState) -> Unit) { synchronized(this) { listeners.remove(listener) } }
    private fun notifyChanged() {
        val (state, targets) = synchronized(this) { MicrophoneState(owner != null, failed, explicitStart) to listeners.toList() }
        targets.forEach { runCatching { it(state) } }
    }
    internal fun acquire(capture: MicrophoneCapture): Boolean {
        val acquired = synchronized(this) {
            if (owner != null) false else { owner = capture; failed = false; retry = null; true }
        }
        if (acquired) notifyChanged()
        return acquired
    }
    internal fun failure(capture: MicrophoneCapture) {
        val changed = synchronized(this) { if (owner !== capture) false else { failed = true; true } }
        if (changed) notifyChanged()
    }
    internal fun released(capture: MicrophoneCapture) {
        val changed = synchronized(this) {
            if (owner !== capture) false else { owner = null; failed = false; retry = null; true }
        }
        if (changed) notifyChanged()
    }
    internal fun setRetry(capture: MicrophoneCapture, action: () -> Unit) {
        synchronized(this) { if (owner === capture) retry = action }
        notifyChanged()
    }
    override fun retryRelease() {
        val pending = synchronized(this) {
            if (!failed || retry == null || owner == null) null else (owner!! to retry!!).also { failed = false }
        }
        if (pending != null) {
            notifyChanged()
            if (runCatching { pending.second() }.isFailure) failure(pending.first)
        }
    }
    override fun requireExplicitStart() { synchronized(this) { explicitStart = true } }
    override fun acceptExplicitStart() { synchronized(this) { explicitStart = false } }
}
