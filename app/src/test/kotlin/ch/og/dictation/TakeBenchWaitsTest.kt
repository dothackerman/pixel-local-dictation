package ch.og.dictation

import ch.og.dictation.history.HistoryIo
import ch.og.dictation.take.FakeMicrophone
import ch.og.dictation.take.slowCaptureReports
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.annotation.LooperMode

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
@LooperMode(LooperMode.Mode.PAUSED)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class TakeBenchWaitsTest {
    @Test fun closingWaitsForTheStopThatDestroyingTheServiceStarts() {
        slowCaptureReports().use {
            TakeBench().use { bench ->
                bench.open()
                bench.speak()
            }
        }
    }

    @Test fun finishingWaitsForACaptureThatReportsAfterItFreedTheMicrophone() {
        TakeBench(perTakeMicrophones = true).use { bench ->
            val input = FakeMicrophone()
            bench.plug(input)
            bench.open()
            bench.feed(input, 1000, 1)
            bench.decode.drain()
            slowCaptureReports().use {
                bench.press(R.id.microphone)
                bench.finish()
                bench.settleHistory()
                assertEquals(1, bench.commits())
            }
        }
    }

    @Test fun aSlowHistoryThreadIsWaitedFor() {
        TakeBench().use { bench ->
            HistoryIo.executor.execute { Thread.sleep(2_500) }
            bench.settleHistory()
        }
    }
}
