package ch.og.dictation.takerecord

import ch.og.dictation.take.ManualExecutor
import java.io.File
import java.nio.file.Files
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class TakeRecordStoreTest {
    private class SetClock(var now: Instant = Instant.EPOCH) : Clock() {
        override fun getZone(): ZoneId = ZoneOffset.ofHours(1)
        override fun withZone(zone: ZoneId) = this
        override fun instant() = now
    }

    private val folder = Files.createTempDirectory("take-records").toFile()
    private val root = File(folder, "take-records")
    private val clock = SetClock()
    private val io = ManualExecutor()
    private val writeFailures = mutableListOf<Exception>()
    private val removalFailures = mutableListOf<Exception>()
    private val store = TakeRecordStore(root, clock, io,
        onWriteFailure = { writeFailures += it },
        onRemovalFailure = { removalFailures += it },
    )
    private val record = TakeRecord(TakeRecordOutcome.STOP, inserted = true)

    @After fun tearDown() { folder.deleteRecursively() }

    private fun takeStartingAt(instant: String): TakeRecords {
        clock.now = Instant.parse(instant)
        return store.takeStarting()
    }

    private fun takeAt(instant: String) {
        takeStartingAt(instant).keep(record, null)
        io.drain()
    }

    private fun files() = root.listFiles().orEmpty().associate { it.name to it.readText() }

    @Test fun theMinuteAndSecondOfATakeNeverReachTheFile() {
        takeAt("2026-12-23T06:47:31.987Z")
        val (name, text) = files().entries.single()
        assertEquals("take-records-2026-12.jsonl", name)
        assertEquals("2026-12-23T07:00:00+01:00", JSONObject(text).getString("time"))
        for (part in listOf("47", "31", "987")) assertFalse(part, part in text)
    }

    @Test fun eachTakeAppendsOneLineToTheFileOfItsMonth() {
        takeAt("2026-11-30T10:15:00Z")
        takeAt("2026-12-01T10:15:00Z")
        takeAt("2026-12-31T22:59:59Z")
        takeAt("2026-12-31T23:00:00Z")
        assertEquals(mapOf("take-records-2026-11.jsonl" to 1, "take-records-2026-12.jsonl" to 2, "take-records-2027-01.jsonl" to 1),
            files().mapValues { it.value.lines().size - 1 })
        files().forEach { (name, text) -> assertEquals(name, '\n', text.last()) }
    }

    @Test fun aTakeIsRecordedUnderTheHourAndMonthItStartedIn() {
        val take = takeStartingAt("2026-03-31T22:59:59Z")
        clock.now = Instant.parse("2026-03-31T23:00:01Z")
        take.keep(record, null)
        clock.now = Instant.parse("2026-05-02T12:00:00Z")
        io.drain()
        val (name, text) = files().entries.single()
        assertEquals("take-records-2026-03.jsonl", name)
        assertEquals("2026-03-31T23:00:00+01:00", JSONObject(text).getString("time"))
    }

    @Test fun nothingIsWrittenOnTheCallersThread() {
        takeStartingAt("2026-12-23T06:00:00Z").keep(record, null)
        assertEquals(emptyMap<String, String>(), files())
        assertEquals(1, io.waiting)
    }

    @Test fun aRecordAfterATornLineIsALineOfItsOwnAmongWholeOnes() {
        takeAt("2026-12-23T06:00:00Z")
        root.listFiles()!!.single().appendText("{\"schema\":\"dictation.us")
        takeAt("2026-12-23T07:00:00Z")
        val lines = files().values.single().removeSuffix("\n").split('\n')
        assertEquals(listOf("2026-12-23T07:00:00+01:00", "2026-12-23T08:00:00+01:00"), lines.map { JSONObject(it).getString("time") })
    }

    @Test fun aFileThatIsOnlyATornLineHoldsTheNextRecordAlone() {
        root.mkdirs()
        File(root, "take-records-2026-12.jsonl").writeText("{\"sche")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals("stop", JSONObject(files().values.single()).getString("take.outcome"))
    }

    private fun monthFiles(vararg months: String) {
        root.mkdirs()
        for (month in months) File(root, "take-records-$month.jsonl").writeText("{}\n")
    }

    private fun months() = files().keys.map { it.removePrefix("take-records-").removeSuffix(".jsonl") }.sorted()

    @Test fun filesOfMonthsBeforeTheRetentionAreRemovedWhenATakeIsRecorded() {
        monthFiles("2025-12", "2026-07", "2026-08")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(listOf("2026-12"), months())
    }

    @Test fun theFileExactlyThreeMonthsBackIsKeptAndTheOneBeforeItRemoved() {
        monthFiles("2026-08", "2026-09")
        takeAt("2026-12-01T00:00:00Z")
        assertEquals(listOf("2026-09", "2026-12"), months())
    }

    @Test fun monthsAreCountedAcrossTheTurnOfAYear() {
        monthFiles("2025-12", "2026-09", "2026-10", "2026-11", "2026-12")
        takeAt("2026-12-31T23:00:00Z")
        assertEquals(listOf("2026-10", "2026-11", "2026-12", "2027-01"), months())
    }

    @Test fun aClockSetBackRemovesNoLaterMonth() {
        monthFiles("2025-11", "2026-01", "2026-12")
        takeAt("2026-03-15T12:00:00Z")
        assertEquals(listOf("2026-01", "2026-03", "2026-12"), months())
    }

    @Test fun aFileNotNamedAfterAMonthIsLeftAlone() {
        root.mkdirs()
        val others = listOf("take-records-2020-13.jsonl", "take-records-2020-01.jsonl.bak", "take-records.jsonl",
            "take-records-20-01.jsonl", "notes-2020-01")
        for (name in others) File(root, name).writeText("{}\n")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals((others + "take-records-2026-12.jsonl").toSet(), files().keys)
    }

    private fun unremovableMonth(month: String) {
        val folder = File(root, "take-records-$month.jsonl")
        folder.mkdirs()
        File(folder, "occupant").writeText("")
    }

    @Test fun aRemovalThatFailsIsReportedThrowsNothingAndLeavesTheRecordAndTheOtherRemovals() {
        unremovableMonth("2025-01")
        unremovableMonth("2025-02")
        monthFiles("2025-03")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(2, removalFailures.size)
        assertEquals(0, writeFailures.size)
        assertFalse(File(root, "take-records-2025-03.jsonl").exists())
        assertEquals("stop", JSONObject(File(root, "take-records-2026-12.jsonl").readText()).getString("take.outcome"))
    }

    @Test fun theMonthsAreCountedFromTheStartOfATakeThatEndsInTheNextMonth() {
        monthFiles("2026-09")
        val take = takeStartingAt("2026-12-31T22:00:00Z")
        clock.now = Instant.parse("2027-01-01T00:00:00Z")
        take.keep(record, null)
        io.drain()
        assertEquals(listOf("2026-09", "2026-12"), months())
    }

    @Test fun everyFieldOfTheRegisterIsKeptEquallyLong() {
        val periods = TakeRecordField.entries.groupBy({ it.keptMonths }, { it.key })
        assertEquals("a record file is removed whole, at the shortest period: $periods", 1, periods.size)
    }

    @Test fun aMonthFileSetAsideForExportKeepsItsMonthAndExpiresWithIt() {
        monthFiles("2026-08", "2026-09")
        assertEquals(2, setAsideRecordFiles(root).size)
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(listOf("take-records-2026-09", "take-records-2026-12"),
            setAsideRecordFiles(root).map { it.name.take("take-records-2026-09".length) }.sorted())
    }

    private fun unremovableWaiting(month: String) {
        val file = File(root, "exporting/take-records-$month-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl")
        file.mkdirs()
        File(file, "occupant").writeText("")
    }

    @Test fun aWaitingFileThatCannotBeRemovedIsReportedAndTheOtherRemovalsStillHappen() {
        unremovableWaiting("2025-01")
        unremovableWaiting("2025-02")
        val removable = File(root, "exporting/take-records-2025-03-8f14e45f-ceea-467a-9a36-dedd4bea2543.jsonl")
        removable.writeText("{}\n")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(2, removalFailures.size)
        assertEquals(0, writeFailures.size)
        assertFalse(removable.exists())
    }

    @Test fun aRecordThatCannotBeWrittenIsReportedOnceAndThrowsNothing() {
        root.writeText("not a folder")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(1, writeFailures.size)
        assertEquals(0, removalFailures.size)
    }

    @Test fun nothingIsRemovedWhenTheRecordCannotBeWritten() {
        monthFiles("2025-01")
        File(root, "take-records-2026-12.jsonl").mkdirs()
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(1, writeFailures.size)
        assertEquals("{}\n", File(root, "take-records-2025-01.jsonl").readText())
    }
}
