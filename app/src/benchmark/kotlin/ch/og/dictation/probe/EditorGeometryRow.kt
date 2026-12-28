package ch.og.dictation.probe

import org.json.JSONObject

enum class EditorPhase(val wire: String) {
    START("start"),
    GEOMETRY("geometry"),
    ANIMATION_PREPARE("animationPrepare"),
    ANIMATION_START("animationStart"),
    ANIMATION_PROGRESS("animationProgress"),
    ANIMATION_END("animationEnd"),
    END("end"),
}

enum class EditorStop(val wire: String) { DURATION("duration"), ROWS("rows"), DESTROYED("destroyed") }

data class Edges(val left: Int, val top: Int, val right: Int, val bottom: Int)

data class Bounds(val x: Int, val y: Int, val width: Int, val height: Int)

sealed interface EditorValues {
    val phase: EditorPhase

    data class Start(val durationMs: Long, val maxRows: Int) : EditorValues {
        override val phase get() = EditorPhase.START
    }

    data class Geometry(val imeVisible: Boolean, val ime: Edges, val decor: Bounds, val root: Bounds,
                        val editor: Bounds) : EditorValues {
        override val phase get() = EditorPhase.GEOMETRY
    }

    data class Animation(
        override val phase: EditorPhase, val number: Int, val typeMask: Int, val durationMs: Long,
        val fraction: Float, val interpolatedFraction: Float,
        val lower: Edges? = null, val upper: Edges? = null, val ime: Edges? = null,
    ) : EditorValues

    data class End(val reason: EditorStop, val geometryRows: Int, val observationRows: Int,
                   val sawIme: Boolean) : EditorValues {
        override val phase get() = EditorPhase.END
    }
}

fun editorRow(runStartNs: Long, ns: Long, animationCallback: Boolean, values: EditorValues): JSONObject =
    JSONObject().put("protocol", "editor-geometry-v1")
        .put("clock", "CLOCK_MONOTONIC").put("runStartNs", runStartNs).put("ns", ns)
        .put("mode", if (animationCallback) "animationCallback" else "plain")
        .put("phase", values.phase.wire).put("values", json(values))

private fun json(values: EditorValues): JSONObject = when (values) {
    is EditorValues.Start -> JSONObject().put("durationMs", values.durationMs).put("maxRows", values.maxRows)
    is EditorValues.Geometry -> JSONObject().put("imeVisible", values.imeVisible)
        .put("imeLeft", values.ime.left).put("imeTop", values.ime.top)
        .put("imeRight", values.ime.right).put("imeBottom", values.ime.bottom)
        .put("decor", json(values.decor)).put("root", json(values.root)).put("editor", json(values.editor))
    is EditorValues.Animation -> JSONObject().also { row ->
        values.lower?.let { row.put("lower", json(it)) }
        values.upper?.let { row.put("upper", json(it)) }
        values.ime?.let { row.put("ime", json(it)) }
        row.put("animation", values.number).put("typeMask", values.typeMask).put("durationMs", values.durationMs)
            .put("fraction", values.fraction.toDouble()).put("interpolatedFraction", values.interpolatedFraction.toDouble())
    }
    is EditorValues.End -> JSONObject().put("reason", values.reason.wire).put("geometryRows", values.geometryRows)
        .put("observationRows", values.observationRows).put("sawIme", values.sawIme)
}

private fun json(edges: Edges) = JSONObject().put("left", edges.left)
    .put("top", edges.top).put("right", edges.right).put("bottom", edges.bottom)

private fun json(bounds: Bounds) = JSONObject().put("x", bounds.x).put("y", bounds.y)
    .put("width", bounds.width).put("height", bounds.height)