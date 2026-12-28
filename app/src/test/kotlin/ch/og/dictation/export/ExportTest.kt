package ch.og.dictation.export

import ch.og.dictation.take.getOrHang
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.history.HistoryIo
import ch.og.dictation.storage.Storage
import ch.og.dictation.takerecord.TakeRecord
import ch.og.dictation.takerecord.TakeRecordOutcome
import ch.og.dictation.takerecord.TakeRecordStore
import java.io.File
import java.io.OutputStream
import java.io.RandomAccessFile
import java.nio.file.Files
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import java.util.concurrent.Callable
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import kotlin.concurrent.thread
import org.junit.After
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class ExportTest {
    private val base = Files.createTempDirectory("export").toFile()
    private val storage = Storage.under(base)
    private val records get() = storage.takeRecordsRoot
    private val exportedRecords get() = File(storage.exportRoot!!, "take-records")

    @After fun clean() { base.deleteRecursively() }

    private fun export() = Export(storage).run()

    private fun recordFile(month: String, text: String) {
        records.mkdirs()
        File(records, "take-records-$month.jsonl").writeText(text)
    }

    private fun filesUnder(folder: File) = folder.walkTopDown().filter { it.isFile }.toList()

    private fun exportedRecordTexts() = filesUnder(exportedRecords).map { it.readText() }.sorted()

    @Test fun withNothingToExportNothingIsMoved() {
        assertEquals(ExportOutcome.Empty, export())
        records.mkdirs()
        assertEquals(ExportOutcome.Empty, export())
        assertEquals(false, storage.exportRoot!!.exists())
    }

    private fun recordTake(instant: String, io: Executor = Executor { it.run() }) {
        TakeRecordStore(records, Clock.fixed(Instant.parse(instant), ZoneOffset.UTC), io,
            onWriteFailure = { throw it },
            onRemovalFailure = { throw it },
        ).takeStarting().keep(TakeRecord(TakeRecordOutcome.STOP, inserted = true), null)
    }

    private fun failedExport() {
        exportedRecords.parentFile!!.mkdirs()
        exportedRecords.writeText("not a folder")
        assertEquals(ExportOutcome.Failed, export())
        exportedRecords.delete()
    }

    private fun recordTexts() = filesUnder(records).map { it.readText() }

    @Test fun aWaitingRecordFileOfAMonthBeforeTheRetentionIsRemovedWhenATakeIsRecorded() {
        recordFile("2026-01", "{\"a\":1}\n")
        failedExport()
        assertEquals(listOf("{\"a\":1}\n"), recordTexts())
        recordTake("2026-12-23T06:00:00Z")
        assertEquals(listOf("take-records-2026-12.jsonl"), filesUnder(records).map { it.name })
    }

    @Test fun aWaitingRecordFileWithinTheRetentionStaysAndTheNextExportDeliversIt() {
        recordFile("2026-09", "{\"a\":1}\n")
        failedExport()
        recordTake("2026-12-23T06:00:00Z")
        assertEquals(ExportOutcome.Moved(records = 2, takes = 0), export())
        assertTrue("{\"a\":1}\n" in exportedRecordTexts())
        assertEquals(emptyList<File>(), filesUnder(records))
    }

    @Test fun aWaitingFileWhoseNameHasNoMonthIsNeverRemovedByAgeAndTheNextExportMovesIt() {
        val waiting = File(records, "exporting").apply { mkdirs() }
        val names = listOf("notes-2020-01.jsonl", "take-records-2020-13-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl")
        for (name in names) File(waiting, name).writeText("{\"a\":1}\n")
        recordTake("2026-12-23T06:00:00Z")
        assertEquals(names.toSet(), waiting.list()!!.toSet())
        assertEquals(ExportOutcome.Moved(records = 3, takes = 0), export())
        assertTrue(filesUnder(exportedRecords).map { it.name }.containsAll(names))
    }

    @Test fun aWaitingRecordFileAnExportIsMovingIsNotRemovedUnderIt() {
        val waiting = File(records, "exporting").apply { mkdirs() }
        val moving = File(waiting, "take-records-2026-01-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl")
        assertEquals(0, ProcessBuilder("mkfifo", moving.path).start().waitFor())
        val exportThread = Executors.newSingleThreadExecutor()
        val writer = CompletableFuture<OutputStream>()
        try {
            val outcome = exportThread.submit(Callable { export() })
            thread(isDaemon = true) { writer.complete(moving.outputStream()) }
            val opened = try {
                writer.get(10, TimeUnit.SECONDS)
            } catch (e: TimeoutException) {
                throw AssertionError("aWaitingRecordFileAnExportIsMovingIsNotRemovedUnderIt: no Export opened the waiting file within 10 s", e)
            }
            opened.use { exportIsReading ->
                recordTake("2026-12-23T06:00:00Z", HistoryIo.executor)
                assertThrows(TimeoutException::class.java) { HistoryIo.executor.submit {}.get(300, TimeUnit.MILLISECONDS) }
                assertTrue(moving.exists())
                exportIsReading.write("{\"a\":1}\n".toByteArray())
            }
            assertEquals(ExportOutcome.Moved(records = 1, takes = 0), outcome.get(10, TimeUnit.SECONDS))
            assertEquals(listOf("{\"a\":1}\n"), exportedRecordTexts())
        } finally {
            if (!writer.isDone && moving.exists()) RandomAccessFile(moving, "rw").use { writer.get(10, TimeUnit.SECONDS).close() }
            exportThread.shutdown()
        }
    }

    @Test fun aTornLastLineIsNotExported() {
        recordFile("2026-11", "{\"sche")
        recordFile("2026-12", "{\"a\":1}\n{\"a\":")
        assertEquals(ExportOutcome.Moved(records = 1, takes = 0), export())
        assertEquals(listOf("{\"a\":1}\n"), exportedRecordTexts())
        assertEquals(emptyList<File>(), filesUnder(records))
    }

    @Test fun withoutAnExportFolderExportFailsAndMovesNothing() {
        recordFile("2026-12", "{\"a\":1}\n")
        assertEquals(ExportOutcome.Failed, Export(Storage.under(base) { null }).run())
        assertEquals(listOf("take-records-2026-12.jsonl"), filesUnder(records).map { it.name })
        assertEquals(false, File(base, "external").exists())
    }

    private val collected get() = CollectedTakeStore.of(storage)
    private val recordings get() = storage.recordingsRoot
    private val exportedTakes get() = File(storage.exportRoot!!, "collected-takes")
    private val record = JSONObject().put("take.configuration", JSONObject.NULL).put("language", "de")

    private fun take(name: String, text: String = "Synthetic") {
        assertEquals(name, collected.save(ByteArray(4), text, record, name))
    }

    private fun contents(folder: File) = filesUnder(folder).associate { it.relativeTo(folder).path to it.readBytes().toList() }

    @Test fun aCollectedTakeMovesAsAPairAndStillCountsTowardTheCap() {
        take("a")
        take("b")
        val before = contents(recordings)
        assertEquals(ExportOutcome.Moved(records = 0, takes = 2), export())
        assertEquals(before.mapKeys { "${it.key.substringBefore('.')}/${it.key}" }, contents(exportedTakes))
        assertEquals(emptyList<File>(), filesUnder(recordings))
        assertEquals(0, collected.takeCount())
        assertEquals(2, collected.fill(CollectionGroup.GERMAN))
    }

    @Test fun halfAPairIsNotExported() {
        recordings.mkdirs()
        File(recordings, "a.wav").writeText("audio")
        File(recordings, "b.json").writeText("{}")
        File(recordings, "c.wav.part").writeText("audio")
        assertEquals(ExportOutcome.Empty, export())
        assertEquals(false, storage.exportRoot!!.exists())
        assertEquals(3, filesUnder(recordings).size)
    }

    @Test fun anExportedTakeIsNeverOverwritten() {
        take("a", "first")
        export()
        val first = contents(exportedTakes)
        take("a", "second")
        assertEquals(ExportOutcome.Moved(records = 0, takes = 1), export())
        val both = contents(exportedTakes)
        assertEquals(setOf("a/a.wav", "a/a.json", "a-2/a-2.wav", "a-2/a-2.json"), both.keys)
        assertEquals(first, both.filterKeys { it.startsWith("a/") })
    }

    @Test fun aBrokenRemovalIsFinishedByTheSecondTapWithoutADuplicate() {
        take("a")
        assertTrue(recordings.setWritable(false))
        try {
            assertEquals(ExportOutcome.Failed, export())
            assertEquals(2, filesUnder(recordings).size)
        } finally { recordings.setWritable(true) }
        assertEquals(ExportOutcome.Moved(records = 0, takes = 1), export())
        assertEquals(setOf("a/a.wav", "a/a.json"), contents(exportedTakes).keys)
        assertEquals(emptyList<File>(), filesUnder(recordings))
    }

    @Test fun aPartLeftAfterItsPairWasExportedIsRemoved() {
        take("a")
        val sidecar = File(recordings, "a.json").readBytes()
        export()
        File(recordings, "a.json").writeBytes(sidecar)
        export()
        assertEquals(setOf("a/a.wav", "a/a.json"), contents(exportedTakes).keys)
        assertEquals(emptyList<File>(), filesUnder(recordings))
    }

    @Test fun aCopyThatBrokeOffIsMadeAgain() {
        take("a")
        File(exportedTakes, "a.part").mkdirs()
        File(exportedTakes, "a.part/a.json").writeText("{")
        export()
        assertEquals(setOf("a/a.wav", "a/a.json"), contents(exportedTakes).keys)
        assertFalse(File(exportedTakes, "a.part").exists())
    }

    @Test fun aTakeThatCannotBeCopiedStaysWhereItIs() {
        take("a")
        exportedTakes.parentFile!!.mkdirs()
        exportedTakes.writeText("not a folder")
        assertEquals(ExportOutcome.Failed, export())
        assertEquals(2, filesUnder(recordings).size)
        exportedTakes.delete()
        assertEquals(ExportOutcome.Moved(records = 0, takes = 1), export())
    }

    @Test fun aTakeRecordFileLeftAfterItsCopyIsNotExportedTwice() {
        val name = "take-records-2026-12-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl"
        for (folder in listOf(File(records, "exporting"), exportedRecords)) {
            folder.mkdirs()
            File(folder, name).writeText("{\"a\":1}\n")
        }
        export()
        assertEquals(listOf(name), filesUnder(exportedRecords).map { it.name })
        assertEquals(emptyList<File>(), filesUnder(records))
    }

    @Test fun anExportedRecordFileIsNeverOverwritten() {
        val name = "take-records-2026-12-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl"
        File(records, "exporting").mkdirs()
        File(records, "exporting/$name").writeText("{\"a\":2}\n")
        exportedRecords.mkdirs()
        File(exportedRecords, name).writeText("{\"a\":1}\n")
        export()
        assertEquals("{\"a\":1}\n", File(exportedRecords, name).readText())
        assertEquals(listOf("{\"a\":1}\n", "{\"a\":2}\n"), exportedRecordTexts())
    }

    @Test fun recordFilesMoveOnTheThreadThatWritesThemSoNoQueuedLineIsLost() {
        val recordThread = Executors.newSingleThreadExecutor()
        val exportThread = Executors.newSingleThreadExecutor()
        val busy = CountDownLatch(1)
        try {
            recordFile("2026-12", "{\"a\":1}\n")
            recordThread.execute { busy.await() }
            recordThread.execute { File(records, "take-records-2026-12.jsonl").appendText("{\"a\":2}\n") }
            val outcome = exportThread.submit(Callable { Export(storage, recordThread).run() })
            assertThrows(TimeoutException::class.java) { outcome.get(300, TimeUnit.MILLISECONDS) }
            assertFalse(exportedRecords.exists())
            busy.countDown()
            assertEquals(ExportOutcome.Moved(records = 2, takes = 0), outcome.getOrHang("the Export finished once the record thread was free"))
            assertEquals(listOf("{\"a\":1}\n{\"a\":2}\n"), exportedRecordTexts())
        } finally {
            busy.countDown()
            recordThread.shutdown()
            exportThread.shutdown()
        }
    }

    @Test fun aDeleteAfterAnExportRemovesTheExportedTakesAndTouchesNoTakeRecord() {
        take("a")
        recordFile("2026-12", "{\"a\":1}\n")
        export()
        recordFile("2026-12", "{\"a\":2}\n")
        File(records, "exporting").mkdirs()
        File(records, "exporting/take-records-2026-11-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl").writeText("{\"a\":3}\n")
        File(exportedRecords, "take-records-2026-10-aside.jsonl.part").writeText("{\"a\"")
        val private = contents(records)
        val exported = contents(exportedRecords)
        assertTrue("exported takes are still on the phone", collected.keepsFiles())
        assertTrue(collected.deleteCollectedTakes())
        assertEquals(exported, contents(exportedRecords))
        assertEquals(private, contents(records))
        assertEquals(emptyList<File>(), filesUnder(exportedTakes) + filesUnder(recordings))
        assertFalse(collected.keepsFiles())
    }

    @Test fun aDeleteRemovesEveryCollectedTakeABrokenExportLeft() {
        take("a")
        val sidecar = File(recordings, "a.json").readBytes()
        export()
        File(recordings, "a.json").writeBytes(sidecar)
        take("b")
        File(exportedTakes, "b.part").mkdirs()
        File(exportedTakes, "b.part/b.wav").writeText("audio")
        assertTrue(collected.deleteCollectedTakes())
        assertEquals(emptyList<File>(), filesUnder(exportedTakes) + filesUnder(recordings))
    }

    @Test fun exportedTakeRecordsAloneAreNoCollectedTakeToDelete() {
        recordFile("2026-12", "{\"a\":1}\n")
        export()
        assertFalse(collected.keepsFiles())
    }

    @Test fun aDeleteBeforeARunningExportReachesTheTakesLeavesNoneAndTheRecordsStillMove() {
        take("a")
        recordFile("2026-12", "{\"a\":1}\n")
        val running = Export(storage)
        assertTrue(collected.deleteCollectedTakes())
        assertEquals(ExportOutcome.Moved(records = 1, takes = 0), running.run())
        assertEquals(listOf("{\"a\":1}\n"), exportedRecordTexts())
        assertEquals(emptyList<File>(), filesUnder(exportedTakes) + filesUnder(recordings))
    }

    @Test fun aDeleteThatCannotReachTheExportFolderFails() {
        take("a")
        assertFalse(CollectedTakeStore.of(Storage.under(base) { null }).deleteCollectedTakes())
        assertEquals(emptyList<File>(), filesUnder(recordings))
    }

    @Test fun aFileNamedAfterNoMonthIsNoTakeRecordFile() {
        recordFile("2020-13", "{\"a\":1}\n")
        assertEquals(ExportOutcome.Empty, export())
        assertEquals(listOf("take-records-2020-13.jsonl"), filesUnder(records).map { it.name })
    }

    @Test fun aTakeRecordFileMovesToTheExportFolderLineForLine() {
        recordFile("2026-12", "{\"a\":1}\n{\"a\":2}\n")
        assertEquals(ExportOutcome.Moved(records = 2, takes = 0), export())
        assertEquals(listOf("{\"a\":1}\n{\"a\":2}\n"), exportedRecordTexts())
        assertEquals(emptyList<File>(), filesUnder(records))
    }

    @Test fun aSecondExportOfTheSameMonthAddsAFileAndOverwritesNone() {
        recordFile("2026-12", "{\"a\":1}\n")
        export()
        val first = filesUnder(exportedRecords).single()
        recordFile("2026-12", "{\"a\":2}\n")
        assertEquals(ExportOutcome.Moved(records = 1, takes = 0), export())
        assertEquals("{\"a\":1}\n", first.readText())
        assertEquals(listOf("{\"a\":1}\n", "{\"a\":2}\n"), exportedRecordTexts())
        filesUnder(exportedRecords).forEach {
            assertEquals(it.name, true, Regex("take-records-2026-12-[0-9a-f-]{36}\\.jsonl").matches(it.name))
        }
    }
}
