package ch.og.dictation.diagnostics

import ch.og.dictation.probe.EditorValues
import ch.og.dictation.probe.editorRow

class EditorRow(
    private val runStartNs: Long, private val ns: Long, private val animationCallback: Boolean,
    private val values: EditorValues,
) : LabRow {
    override fun json() = editorRow(runStartNs, ns, animationCallback, values)
}
