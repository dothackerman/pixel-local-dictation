package ch.og.dictation.history

import ch.og.dictation.take.FakeCapture
import ch.og.dictation.take.ManualExecutor
import ch.og.dictation.take.syntheticRuntime
import ch.og.dictation.recognition.Chunk
import ch.og.dictation.recognition.Segmenter
import ch.og.dictation.take.TakeOutput
import ch.og.dictation.take.TakeResult
import java.nio.file.Files
import java.util.concurrent.Executor
import org.junit.Assert.*
import org.junit.Test

class InterruptionHistoryTest {
    @Test fun interruptionSavesOnlyAcceptedAudioWithoutInserting() {
        val directory = Files.createTempDirectory("interrupted-history").toFile()
        try {
            val decode = ManualExecutor()
            val io = ManualExecutor()
            val direct = Executor { it.run() }
            val capture = FakeCapture(acknowledgesCancel = true)
            var inserted = false
            var returned = false
            var result: TakeResult? = null
            val output = object : TakeOutput {
                override fun preview(text: String) {}
                override fun commit(text: String): Boolean { inserted = true; return true }
                override fun returnToKeyboard(): Boolean { returned = true; return true }
                override fun finished(value: TakeResult, pcm: ByteArray) { result = value }
            }
            val segments = { object : Segmenter {
                private var tail: FloatArray? = null
                override fun accept(samples: FloatArray): List<Chunk> {
                    if (samples[0] == 1f) return listOf(Chunk(samples, true))
                    tail = samples
                    return emptyList()
                }
                override fun flush() = tail?.let { listOf(Chunk(it, true)) } ?: emptyList()
                override fun reset() {}
            } }
            val runtime = syntheticRuntime(decode, segments) { "word" }
            val take = runtime.open(capture, HistoryTakeOutput(output, { HistoryStore(directory) }, io,
                { fail("save failed") }, id = "00000000-0000-0000-0000-000000000045", delivery = direct), direct)
            take.start()
            capture.feed(floatArrayOf(1f))
            capture.feed(floatArrayOf(2f))
            var released = false
            take.interrupt { released = true }
            capture.feed(floatArrayOf(3f))
            capture.drained(Result.success(byteArrayOf(1)))
            assertTrue(released)
            assertNull(result)
            decode.drain()
            assertNull(result)
            io.drain()
            assertEquals("word word", HistoryStore(directory).list().single().text)
            assertEquals(HistoryCompletion.INTERRUPTED, HistoryStore(directory).list().single().completion)
            assertTrue(result!!.historySaved)
            assertFalse(inserted)
            assertFalse(returned)
        } finally { directory.deleteRecursively() }
    }
    @Test fun interruptionWhileCompletedWriteAwaitsDeliveryNeverInserts() {
        val directory = Files.createTempDirectory("interrupted-stage").toFile()
        try {
            val io = ManualExecutor()
            val delivery = ManualExecutor()
            val direct = Executor { it.run() }
            val capture = FakeCapture(acknowledgesCancel = true)
            var inserted = false
            var finished: TakeResult? = null
            val output = object : TakeOutput {
                override fun preview(text: String) {}
                override fun commit(text: String): Boolean { inserted = true; return true }
                override fun returnToKeyboard(): Boolean { fail("must not return"); return false }
                override fun finished(result: TakeResult, pcm: ByteArray) { finished = result }
            }
            val runtime = syntheticRuntime { "word" }
            val take = runtime.open(capture, HistoryTakeOutput(output, { HistoryStore(directory) }, io,
                { fail("save failed") }, id = "00000000-0000-0000-0000-000000000046", delivery = delivery), delivery)
            take.start()
            capture.feed(floatArrayOf(1f))
            take.stop()
            capture.drained(Result.success(byteArrayOf()))
            delivery.drain()
            io.drain()
            take.interrupt()
            delivery.drain()
            io.drain()
            delivery.drain()
            assertFalse(inserted)
            assertTrue(finished!!.historySaved)
            val entry = HistoryStore(directory).list().single()
            assertEquals("word", entry.text)
            assertEquals(HistoryCompletion.COMPLETE, entry.completion)
            assertEquals(HistoryDelivery.NOT_ATTEMPTED, entry.delivery)
        } finally { directory.deleteRecursively() }
    }

    @Test fun emptyInterruptedTakeLeavesNoActiveHistoryOwner() {
        val directory = Files.createTempDirectory("interrupted-empty").toFile()
        try {
            val id = "00000000-0000-0000-0000-000000000047"
            val direct = Executor { it.run() }
            val capture = FakeCapture(acknowledgesCancel = true)
            val output = object : TakeOutput {
                override fun preview(text: String) {}
                override fun commit(text: String) = false
                override fun returnToKeyboard() = false
                override fun finished(result: TakeResult, pcm: ByteArray) {}
            }
            val runtime = syntheticRuntime { "" }
            val take = runtime.open(capture, HistoryTakeOutput(output, { HistoryStore(directory) }, direct,
                { fail("save failed") }, id = id), direct)
            take.start()
            assertTrue(id in HistoryProcess.owner.activeIds())
            take.interrupt()
            capture.drained(Result.success(byteArrayOf()))
            assertFalse(id in HistoryProcess.owner.activeIds())
            assertTrue(HistoryStore(directory).list().isEmpty())
        } finally { directory.deleteRecursively() }
    }

}
