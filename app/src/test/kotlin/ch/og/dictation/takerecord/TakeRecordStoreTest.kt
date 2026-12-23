package ch.og.dictation.takerecord

import java.nio.file.Files
import java.time.Clock
import java.time.Instant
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
    private val root = Files.createTempDirectory("take-records").toFile()

    @After fun tearDown() { root.deleteRecursively() }

    private fun store(instant: String) =
        TakeRecordStore(root, Clock.fixed(Instant.parse(instant), ZoneOffset.ofHours(1)))

    private val record = TakeRecord(TakeRecordOutcome.STOP, inserted = true)

    @Test fun theMinuteAndSecondOfATakeNeverReachTheFile() {
        store("2026-12-23T06:47:31.987Z").keep(record)
        val file = root.listFiles()!!.single()
        assertEquals("take-records-2026-12.jsonl", file.name)
        val text = file.readText()
        assertEquals("2026-12-23T07:00:00+01:00", JSONObject(text).getString("time"))
        for (part in listOf("47", "31", "987")) assertFalse(part, part in text)
    }

    @Test fun eachTakeAppendsOneLineToTheFileOfItsMonth() {
        store("2026-11-30T10:15:00Z").keep(record)
        store("2026-12-01T10:15:00Z").keep(record)
        store("2026-12-31T22:59:59Z").keep(record)
        store("2026-12-31T23:00:00Z").keep(record)
        assertEquals(mapOf("take-records-2026-11.jsonl" to 1, "take-records-2026-12.jsonl" to 2, "take-records-2027-01.jsonl" to 1),
            root.listFiles()!!.associate { it.name to it.readLines().size })
        root.listFiles()!!.forEach { assertEquals(it.name, '\n', it.readText().last()) }
    }
}
