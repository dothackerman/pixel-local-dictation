package ch.og.dictation.diagnostics

import android.os.Process

class CrashHandler private constructor(private val platform: Thread.UncaughtExceptionHandler?) :
    Thread.UncaughtExceptionHandler {
    override fun uncaughtException(thread: Thread, failure: Throwable) {
        try {
            Diagnostics.log(LogEvent.UNCAUGHT_EXCEPTION, failure = failure)
            platform?.uncaughtException(thread, withoutMessages(failure))
        } finally {
            Process.killProcess(Process.myPid())
        }
    }

    private fun withoutMessages(failure: Throwable): Throwable =
        checkNotNull(Diagnostics.causes(failure).foldRight(null as Throwable?) { original, cause ->
            Throwable(original.javaClass.name, cause).apply { stackTrace = original.stackTrace }
        })

    companion object {
        fun install() {
            Thread.setDefaultUncaughtExceptionHandler(CrashHandler(Thread.getDefaultUncaughtExceptionHandler()))
        }
    }
}
