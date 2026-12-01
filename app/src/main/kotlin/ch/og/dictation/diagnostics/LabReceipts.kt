package ch.og.dictation.diagnostics

import android.util.Log
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING

object LabReceipts {
    const val MAX_BYTES = 2L * 1024 * 1024

    private val noticed = mutableSetOf<String>()

    @Volatile internal var notice: (message: String, failure: Throwable?) -> Unit = { message, failure ->
        runCatching { if (failure == null) Log.w("LabReceipts", message) else Log.e("LabReceipts", message, failure) }
    }

    fun previous(file: File): File = File(file.parentFile, "${file.nameWithoutExtension}.prev.${file.extension}")

    @Synchronized fun append(file: File, text: String, maxBytes: Long = MAX_BYTES): Boolean = try {
        val bytes = text.toByteArray(Charsets.UTF_8)
        require(bytes.size <= maxBytes) { "${file.name} row exceeds the ${maxBytes}-byte cap" }
        file.parentFile?.mkdirs()
        if (file.length() + bytes.size > maxBytes) {
            Files.move(file.toPath(), previous(file).toPath(), REPLACE_EXISTING, ATOMIC_MOVE)
            once(file, "rotated") { notice("${file.name} reached the cap; older rows moved to ${previous(file).name}", null) }
        }
        file.appendBytes(bytes)
        true
    } catch (e: Exception) {
        once(file, "failed") { notice("${file.name} receipt unavailable", e) }
        false
    }

    @Synchronized fun lines(file: File): List<String> = listOf(previous(file), file)
        .filter { it.isFile }.flatMap { it.readLines() }.filter { it.isNotBlank() }

    private fun once(file: File, kind: String, tell: () -> Unit) {
        if (noticed.add("${file.absolutePath}:$kind")) tell()
    }
}
