package ch.og.dictation.take

import android.os.Looper
import ch.og.dictation.history.HistoryIo
import java.util.concurrent.BlockingQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.ExecutorService
import java.util.concurrent.Future
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import org.robolectric.Shadows.shadowOf

const val HANG_GUARD_SECONDS = 60L

class HangGuard(private val what: String) {
    private val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(HANG_GUARD_SECONDS)
    fun check() { if (System.nanoTime() - deadline > 0) never(what) }
}

private fun never(what: String): Nothing =
    throw AssertionError("never: $what (hang guard: $HANG_GUARD_SECONDS s passed, which only a hang does)")

fun awaitUntil(what: String, step: () -> Unit = {}, condition: () -> Boolean) {
    val guard = HangGuard(what)
    while (!condition()) { step(); guard.check(); Thread.sleep(2) }
    step()
}

fun CountDownLatch.awaitOrHang(what: String) { if (!await(HANG_GUARD_SECONDS, TimeUnit.SECONDS)) never(what) }

fun <T> Future<T>.getOrHang(what: String): T =
    try { get(HANG_GUARD_SECONDS, TimeUnit.SECONDS) } catch (_: TimeoutException) { never(what) }

fun <T : Any> BlockingQueue<T>.takeOrHang(what: String): T = poll(HANG_GUARD_SECONDS, TimeUnit.SECONDS) ?: never(what)

fun Thread.joinOrHang(what: String) {
    join(TimeUnit.SECONDS.toMillis(HANG_GUARD_SECONDS))
    if (isAlive) never(what)
}

fun ExecutorService.awaitTerminationOrHang(what: String) {
    if (!awaitTermination(HANG_GUARD_SECONDS, TimeUnit.SECONDS)) never(what)
}

fun <T> returnedOrHang(what: String, call: () -> T): T {
    val result = FutureTask(call)
    Thread(result, "returned-or-hang").apply { isDaemon = true }.start()
    return result.getOrHang(what)
}

fun awaitHistoryThread() { HistoryIo.executor.submit {}.getOrHang("the History thread finished its queue") }

fun idleMain() = shadowOf(Looper.getMainLooper()).idle()
