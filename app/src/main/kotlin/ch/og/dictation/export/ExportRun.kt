package ch.og.dictation.export

import android.os.Handler
import android.os.Looper
import kotlin.concurrent.thread

class ExportRun {
    private val main = Handler(Looper.getMainLooper())
    var running = false
        private set
    var outcome: ExportOutcome? = null
        private set
    var deleteOfferWaiting = false
        private set
    private val watchers = linkedSetOf<() -> Unit>()

    fun watch(watcher: () -> Unit) {
        watchers += watcher
    }

    fun unwatch(watcher: () -> Unit, closing: Boolean) {
        watchers -= watcher
        if (closing && watchers.isEmpty()) outcome = null
    }

    private fun changed() = watchers.toList().forEach { it() }

    fun offerDelete(waiting: Boolean) {
        deleteOfferWaiting = waiting
        changed()
    }

    fun start(export: Export) {
        if (running) return
        running = true
        outcome = null
        changed()
        thread {
            val result = export.run()
            main.post {
                running = false
                outcome = result
                changed()
            }
        }
    }

    fun forget() {
        outcome = null
        changed()
    }
}
