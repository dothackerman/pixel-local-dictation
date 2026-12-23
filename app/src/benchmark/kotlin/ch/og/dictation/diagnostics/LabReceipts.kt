package ch.og.dictation.diagnostics

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import org.json.JSONObject

sealed interface LabRow { fun json(): JSONObject }

object LabReceipts {
    const val MAX_BYTES = 2L * 1024 * 1024

    private val noticed = mutableSetOf<String>()

    @Volatile internal var notice: (event: LogEvent, receipt: LabReceipt, failure: Throwable?) -> Unit = { event, receipt, failure ->
        runCatching { Diagnostics.log(event, LogFact(LogKey.RECEIPT, receipt), failure = failure) }
    }

    fun previous(file: File): File = File(file.parentFile, "${file.nameWithoutExtension}.prev.${file.extension}")

    @Synchronized fun append(file: File, row: LabRow, maxBytes: Long = MAX_BYTES): Boolean = try {
        val bytes = (row.json().toString() + "\n").toByteArray(Charsets.UTF_8)
        require(bytes.size <= maxBytes) { "${file.name} row exceeds the ${maxBytes}-byte cap" }
        file.parentFile?.mkdirs()
        if (file.length() + bytes.size > maxBytes) {
            Files.move(file.toPath(), previous(file).toPath(), REPLACE_EXISTING, ATOMIC_MOVE)
            once(file, "rotated") { notice(LogEvent.LAB_RECEIPTS_ROTATED, LabReceipt.of(file), null) }
        }
        file.appendBytes(bytes)
        true
    } catch (e: Exception) {
        once(file, "failed") { notice(LogEvent.LAB_RECEIPT_UNAVAILABLE, LabReceipt.of(file), e) }
        false
    }

    @Synchronized fun lines(file: File): List<String> = listOf(previous(file), file)
        .filter { it.isFile }.flatMap { it.readLines() }.filter { it.isNotBlank() }

    private fun once(file: File, kind: String, tell: () -> Unit) {
        if (noticed.add("${file.absolutePath}:$kind")) tell()
    }
}
