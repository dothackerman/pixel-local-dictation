package ch.og.dictation.storage

import java.io.File

internal const val COLLECTS_WITHOUT_OPT_IN = false

internal fun copyTarget(system: Clipboard): Clipboard = system

@Suppress("UNUSED_PARAMETER")
internal fun recordingsFolder(files: File, noBackup: File): File = File(noBackup, "benchmark")

@Suppress("UNUSED_PARAMETER")
internal fun earlierRecordingsFolder(files: File): File? = File(files, "benchmark")
