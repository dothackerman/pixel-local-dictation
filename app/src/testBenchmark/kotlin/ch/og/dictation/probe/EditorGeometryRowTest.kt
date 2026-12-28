package ch.og.dictation.probe

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class EditorGeometryRowTest {
    private fun JSONObject.fields() = keys().asSequence().toSet()

    private fun values(values: EditorValues, animationCallback: Boolean = false): JSONObject {
        val row = editorRow(1L, 2L, animationCallback, values)
        assertEquals(setOf("protocol", "clock", "runStartNs", "ns", "mode", "phase", "values"), row.fields())
        assertEquals(values.phase.wire, row.getString("phase"))
        assertEquals(if (animationCallback) "animationCallback" else "plain", row.getString("mode"))
        return row.getJSONObject("values")
    }

    @Test fun eachRowKeepsItsWireFormat() {
        val edges = Edges(0, 0, 0, 900)
        val bounds = Bounds(0, 0, 10, 20)
        assertEquals(setOf("durationMs", "maxRows"), values(EditorValues.Start(90_000L, 4096)).fields())
        val geometry = values(EditorValues.Geometry(true, edges, bounds, bounds, bounds))
        assertEquals(setOf("imeVisible", "imeLeft", "imeTop", "imeRight", "imeBottom", "decor", "root", "editor"), geometry.fields())
        assertEquals(900, geometry.getInt("imeBottom"))
        assertEquals(setOf("x", "y", "width", "height"), geometry.getJSONObject("editor").fields())
        val animation = values(EditorValues.Animation(EditorPhase.ANIMATION_START, 1, 8, 250L, 0f, 0.5f,
            lower = edges, upper = edges), animationCallback = true)
        assertEquals(setOf("lower", "upper", "animation", "typeMask", "durationMs", "fraction", "interpolatedFraction"), animation.fields())
        assertEquals(setOf("left", "top", "right", "bottom"), animation.getJSONObject("upper").fields())
        assertEquals(0.5, animation.getDouble("interpolatedFraction"), 0.0)
        val end = values(EditorValues.End(EditorStop.ROWS, 1, 2, false))
        assertEquals(setOf("reason", "geometryRows", "observationRows", "sawIme"), end.fields())
        assertEquals("rows", end.getString("reason"))
    }
}