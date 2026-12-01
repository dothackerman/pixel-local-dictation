package ch.og.dictation.storage

internal const val SAVES_RECORDINGS = true

@Suppress("UNUSED_PARAMETER")
internal fun copyTarget(system: Clipboard): Clipboard = InAppClipboard()

internal class InAppClipboard : Clipboard {
    @Volatile var text: String? = null
        private set
    override fun copy(text: String) { this.text = text }
}

val Storage.copiedText: String? get() = (clipboard as InAppClipboard).text
