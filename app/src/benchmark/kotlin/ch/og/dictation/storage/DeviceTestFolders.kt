package ch.og.dictation.storage

import java.io.File

fun Storage.testHistoryRoot(name: String): File = File(historyRoot.parentFile, "test/$name")

val Storage.scratchFolder: File get() = File(labFolder.parentFile, "test/scratch")
