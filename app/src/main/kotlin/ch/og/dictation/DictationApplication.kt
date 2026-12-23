package ch.og.dictation

import ch.og.dictation.diagnostics.CrashHandler
import ch.og.dictation.history.startHistory
import android.app.Application
import android.content.Context

open class DictationApplication : Application() {
    @Volatile private var current: Wiring? = null

    val wiring: Wiring
        get() = current ?: synchronized(this) { current ?: Wiring.forApp(this).also { current = it } }

    internal fun replaceWiring(value: Wiring) { synchronized(this) { current = value } }

    override fun attachBaseContext(base: Context) {
        super.attachBaseContext(base)
        CrashHandler.install()
    }

    override fun onCreate() {
        super.onCreate()
        startHistory(owns = getProcessName() == applicationInfo.processName, root = wiring.storage.historyRoot)
    }
}
