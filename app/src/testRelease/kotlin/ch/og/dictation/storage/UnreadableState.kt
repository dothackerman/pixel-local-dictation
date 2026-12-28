package ch.og.dictation.storage

import java.io.File
import org.robolectric.RuntimeEnvironment

internal val stateFile get() = File(RuntimeEnvironment.getApplication().noBackupFilesDir, "collected-takes.xml")

internal val unreadableStates: Map<String, (File) -> Unit> = linkedMapOf(
    "truncated" to { file -> file.writeBytes(file.readBytes().let { it.copyOf(it.size / 2) }) },
    "empty" to { file -> file.writeBytes(ByteArray(0)) },
    "a folder" to { file -> file.delete(); File(file, "occupant").apply { file.mkdirs() }.writeText("") },
)
