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
    private val failures = mutableListOf<Exception>()
    private val store = TakeRecordStore(root, clock, io) { failures += it }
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

    @Test fun aRecordThatCannotBeWrittenIsReportedAndThrowsNothing() {
        root.writeText("not a folder")
        takeAt("2026-12-23T06:00:00Z")
        assertEquals(1, failures.size)
    }
}
