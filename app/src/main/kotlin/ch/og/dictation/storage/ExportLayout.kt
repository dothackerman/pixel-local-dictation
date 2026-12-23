package ch.og.dictation.storage

import java.io.File

fun exportedTakeRecords(exportRoot: File) = File(exportRoot, "take-records")

fun exportedCollectedTakes(exportRoot: File) = File(exportRoot, "collected-takes")
