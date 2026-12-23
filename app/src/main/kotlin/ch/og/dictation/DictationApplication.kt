package ch.og.dictation

import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.export.ExportRun
import ch.og.dictation.history.startHistory
import android.app.Application

open class DictationApplication : Application() {
    @Volatile private var current: Wiring? = null

    val wiring: Wiring
        get() = current ?: synchronized(this) { current ?: Wiring.forApp(this).also { current = it } }

    val exportRun by lazy { ExportRun() }

    internal fun replaceWiring(value: Wiring) { synchronized(this) { current = value } }

    override fun onCreate() {
        super.onCreate()
        val mainProcess = getProcessName() == applicationInfo.processName
        if (mainProcess) CollectedTakeStore.of(wiring.storage).moveEarlierRecordings()
        startHistory(owns = mainProcess, root = wiring.storage.historyRoot)
    }
}
