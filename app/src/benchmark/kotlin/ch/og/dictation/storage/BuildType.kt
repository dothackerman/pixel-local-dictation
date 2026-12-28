package ch.og.dictation.storage

import java.io.File

internal const val COLLECTS_WITHOUT_OPT_IN = true

@Suppress("UNUSED_PARAMETER")
internal fun recordingsFolder(files: File, noBackup: File): File = File(files, "benchmark")

@Suppress("UNUSED_PARAMETER")
internal fun earlierRecordingsFolder(files: File): File? = null

@Suppress("UNUSED_PARAMETER")
internal fun copyTarget(system: Clipboard): Clipboard = InAppClipboard()

internal class InAppClipboard : Clipboard {
    @Volatile var text: String? = null
        private set
    override fun copy(text: String) { this.text = text }
}

val Storage.copiedText: String? get() = (clipboard as InAppClipboard).text
