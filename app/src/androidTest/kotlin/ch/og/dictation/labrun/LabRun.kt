package ch.og.dictation.labrun

import ch.og.dictation.diagnostics.LabFailure
import ch.og.dictation.wiring
import android.os.Bundle
import android.util.Log
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File

object LabRun {
    const val INPUTS = "labrun-inputs"
    const val COMPLETED = "LAB RUN completed"
    const val INCOMPLETE = "LAB RUN incomplete"

    private val instrumentation get() = InstrumentationRegistry.getInstrumentation()

    val lab: File get() = instrumentation.targetContext.wiring.storage.labFolder

    fun inputs(kind: String): File = File(File(lab, INPUTS), kind)

    fun measure(name: String, body: (lab: File) -> Unit) {
        val line = try {
            body(lab)
            "$COMPLETED: $name"
        } catch (reason: Throwable) {
            Log.w("LabRun", "$name incomplete", reason)
            "$INCOMPLETE: $name: ${reason.javaClass.simpleName}: ${LabFailure.reason(reason).take(200)}"
        }
        instrumentation.sendStatus(0, Bundle().apply { putString("stream", line + "\n") })
    }
}
