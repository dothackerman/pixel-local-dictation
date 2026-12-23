package ch.og.dictation.storage

import java.io.File

internal const val COLLECTS_WITHOUT_OPT_IN = false

internal fun copyTarget(system: Clipboard): Clipboard = system

internal fun recordingsFolder(files: File, noBackup: File): File {
    val folder = File(noBackup, "benchmark")
    val earlier = File(files, "benchmark")
    if (earlier.isDirectory) {
        folder.mkdirs()
        earlier.listFiles().orEmpty().forEach { it.renameTo(File(folder, it.name)) }
        earlier.delete()
    }
    return folder
}
