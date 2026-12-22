package ch.og.dictation.diagnostics

import java.io.File
import java.nio.file.Files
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

    @Test fun appendsWholeRowsUntilTheCap() {
        val file = file()
        assertTrue(LabReceipts.append(file, "a1\n", maxBytes = 6))
        assertTrue(LabReceipts.append(file, "a2\n", maxBytes = 6))
        assertEquals("a1\na2\n", file.readText())
        assertFalse(LabReceipts.previous(file).exists())
        assertEquals(emptyList<Triple<LogEvent, LabReceipt, Throwable?>>(), notices)
    }

    @Test fun aRowCrossingTheCapRotatesAndKeepsOnlyOnePreviousGeneration() {
        val file = file()
        for (row in listOf("a1\n", "a2\n", "b1\n", "b2\n", "c1\n")) assertTrue(LabReceipts.append(file, row, maxBytes = 6))
        assertEquals("trace.prev.jsonl", LabReceipts.previous(file).name)
        assertEquals("b1\nb2\n", LabReceipts.previous(file).readText())
        assertEquals("c1\n", file.readText())
        assertEquals(listOf("b1", "b2", "c1"), LabReceipts.lines(file))
        assertEquals(listOf("trace.jsonl", "trace.prev.jsonl"), file.parentFile!!.list()!!.sorted())
    }

    @Test fun rotationIsNoticedOncePerFile() {
        val file = file()
        val other = file()
        for (row in listOf("a1\n", "b1\n", "c1\n")) LabReceipts.append(file, row, maxBytes = 4)
        assertEquals(1, notices.size)
        assertEquals(LogEvent.LAB_RECEIPTS_ROTATED, notices.single().first)
        assertNull(notices.single().third)
        for (row in listOf("a1\n", "b1\n")) LabReceipts.append(other, row, maxBytes = 4)
        assertEquals("each file has its own notice", 2, notices.size)
    }

    @Test fun aNoticeNamesItsReceiptByAFixedName() {
        val folder = file().parentFile!!
        for (name in listOf("geometry", "startup", "trace")) {
            for (row in listOf("a1\n", "b1\n")) LabReceipts.append(File(folder, "$name.jsonl"), row, maxBytes = 4)
        }
        assertEquals(listOf(LabReceipt.GEOMETRY, LabReceipt.STARTUP, LabReceipt.OTHER), notices.map { it.second })
    }

    @Test fun aRowLargerThanTheCapFailsOnceNoticedWithoutTouchingFiles() {
        val file = file()
        LabReceipts.append(file, "a1\n", maxBytes = 4)
        assertFalse(LabReceipts.append(file, "toolong\n", maxBytes = 4))
        assertFalse(LabReceipts.append(file, "toolong\n", maxBytes = 4))
        assertEquals("a1\n", file.readText())
        assertFalse(LabReceipts.previous(file).exists())
        assertEquals(1, notices.size)
        assertEquals(LogEvent.LAB_RECEIPT_UNAVAILABLE, notices.single().first)
        assertNotNull(notices.single().third)
    }

    @Test fun aFailedRotationKeepsBothGenerationsAndIsNoticedOnce() {
        val file = file()
        LabReceipts.append(file, "a1\n", maxBytes = 4)
        val blocked = LabReceipts.previous(file).apply { mkdirs() }
        File(blocked, "keep").writeText("older")
        assertFalse(LabReceipts.append(file, "b1\n", maxBytes = 4))
        assertFalse(LabReceipts.append(file, "c1\n", maxBytes = 4))
        assertEquals("a1\n", file.readText())
        assertEquals("older", File(blocked, "keep").readText())
        assertEquals(1, notices.size)
        assertNotNull(notices.single().third)
    }

    @Test fun missingGenerationsReadAsEmpty() {
        assertEquals(emptyList<String>(), LabReceipts.lines(file()))
    }
}