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
    var watcher: (() -> Unit)? = null
    var deleteOfferWaiting = false

    fun start(export: Export) {
        if (running) return
        running = true
        outcome = null
        watcher?.invoke()
        thread {
            val result = export.run()
            main.post {
                running = false
                outcome = result
                watcher?.invoke()
            }
        }
    }

    fun forget() {
        outcome = null
    }
}
