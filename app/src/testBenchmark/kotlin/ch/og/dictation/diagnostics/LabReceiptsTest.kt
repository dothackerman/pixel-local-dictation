package ch.og.dictation.diagnostics

import ch.og.dictation.probe.EditorStop
import ch.og.dictation.probe.EditorValues
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

class LabReceiptsTest {
    private val notices = mutableListOf<Triple<LogEvent, LabReceipt, Throwable?>>()
    private val defaultNotice = LabReceipts.notice

    @Before fun captureNotices() { LabReceipts.notice = { event, receipt, failure -> notices += Triple(event, receipt, failure) } }
    @After fun restoreNotices() { LabReceipts.notice = defaultNotice }

    private fun file() = Files.createTempDirectory("lab-receipts").resolve("lab/trace.jsonl").toFile()

    private fun row(number: Int) = EditorRow(0, 0, false, EditorValues.End(EditorStop.ROWS, number, 0, false))
    private fun text(vararg numbers: Int) = numbers.joinToString("") { "${row(it).json()}\n" }
    private val one = text(1).length.toLong()
    private fun numbers(file: File) = LabReceipts.lines(file).map { JSONObject(it).getJSONObject("values").getInt("geometryRows") }

    @Test fun appendsWholeRowsUntilTheCap() {
        val file = file()
        assertTrue(LabReceipts.append(file, row(1), maxBytes = 2 * one))
        assertTrue(LabReceipts.append(file, row(2), maxBytes = 2 * one))
        assertEquals(text(1, 2), file.readText())
        assertFalse(LabReceipts.previous(file).exists())
        assertEquals(emptyList<Triple<LogEvent, LabReceipt, Throwable?>>(), notices)
    }

    @Test fun aRowCrossingTheCapRotatesAndKeepsOnlyOnePreviousGeneration() {
        val file = file()
        for (number in 1..5) assertTrue(LabReceipts.append(file, row(number), maxBytes = 2 * one))
        assertEquals("trace.prev.jsonl", LabReceipts.previous(file).name)
        assertEquals(text(3, 4), LabReceipts.previous(file).readText())
        assertEquals(text(5), file.readText())
        assertEquals(listOf(3, 4, 5), numbers(file))
        assertEquals(listOf("trace.jsonl", "trace.prev.jsonl"), file.parentFile!!.list()!!.sorted())
    }

    @Test fun rotationIsNoticedOncePerFile() {
        val file = file()
        val other = file()
        for (number in 1..3) LabReceipts.append(file, row(number), maxBytes = one)
        assertEquals(1, notices.size)
        assertEquals(LogEvent.LAB_RECEIPTS_ROTATED, notices.single().first)
        assertNull(notices.single().third)
        for (number in 1..2) LabReceipts.append(other, row(number), maxBytes = one)
        assertEquals("each file has its own notice", 2, notices.size)
    }

    @Test fun aNoticeNamesItsReceiptByAFixedName() {
        val folder = file().parentFile!!
        for (name in listOf("geometry", "startup", "trace")) {
            for (number in 1..2) LabReceipts.append(File(folder, "$name.jsonl"), row(number), maxBytes = one)
        }
        assertEquals(listOf(LabReceipt.GEOMETRY, LabReceipt.STARTUP, LabReceipt.OTHER), notices.map { it.second })
    }

    @Test fun aRowLargerThanTheCapFailsOnceNoticedWithoutTouchingFiles() {
        val file = file()
        LabReceipts.append(file, row(1), maxBytes = one)
        assertFalse(LabReceipts.append(file, row(100), maxBytes = one))
        assertFalse(LabReceipts.append(file, row(100), maxBytes = one))
        assertEquals(text(1), file.readText())
        assertFalse(LabReceipts.previous(file).exists())
        assertEquals(1, notices.size)
        assertEquals(LogEvent.LAB_RECEIPT_UNAVAILABLE, notices.single().first)
        assertNotNull(notices.single().third)
    }

    @Test fun aFailedRotationKeepsBothGenerationsAndIsNoticedOnce() {
        val file = file()
        LabReceipts.append(file, row(1), maxBytes = one)
        val blocked = LabReceipts.previous(file).apply { mkdirs() }
        File(blocked, "keep").writeText("older")
        assertFalse(LabReceipts.append(file, row(2), maxBytes = one))
        assertFalse(LabReceipts.append(file, row(3), maxBytes = one))
        assertEquals(text(1), file.readText())
        assertEquals("older", File(blocked, "keep").readText())
        assertEquals(1, notices.size)
        assertNotNull(notices.single().third)
    }

    @Test fun missingGenerationsReadAsEmpty() {
        assertEquals(emptyList<String>(), LabReceipts.lines(file()))
    }
}