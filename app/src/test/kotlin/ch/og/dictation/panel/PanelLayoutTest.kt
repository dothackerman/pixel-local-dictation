package ch.og.dictation.panel

import ch.og.dictation.R
import android.graphics.Rect
import android.view.ContextThemeWrapper
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ImageButton
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
class PanelLayoutTest {
    private val recording = PanelState(PanelPhase.RECORDING, running = true, ringLive = true)
    private val paused = PanelState(PanelPhase.PAUSED, PanelChoice.RECORDING, running = true)
    private val finishingChoice = PanelState(PanelPhase.FINISHING_CHOICE, PanelChoice.FINISHING, running = true, finishing = true)

    private lateinit var panel: View
    private var shown: PanelFrame? = null

    private fun open() {
        val app = RuntimeEnvironment.getApplication()
        panel = LayoutInflater.from(ContextThemeWrapper(app, R.style.Theme_Dictation)).inflate(R.layout.ime, null)
        shown = null
    }

    private fun show(state: PanelState, widthDp: Int) {
        shown = renderPanel(panel, panelFrame(state), shown, null)
        val width = (widthDp * panel.resources.displayMetrics.density).toInt()
        panel.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
        panel.layout(0, 0, panel.measuredWidth, panel.measuredHeight)
    }

    private fun <T : View> view(id: Int): T = panel.findViewById(id)
    private fun bounds(target: View): Rect {
        val r = Rect(0, 0, target.width, target.height)
        (panel as ViewGroup).offsetDescendantRectToMyCoords(target, r)
        return r
    }

    private fun choiceFitsAtLargeText(widthDp: Int) {
        RuntimeEnvironment.setFontScale(2f)
        open()
        show(recording, widthDp)
        val recordingHeight = panel.height
        show(paused, widthDp)
        val density = panel.resources.displayMetrics.density
        val safe = view<ImageButton>(R.id.choice_safe)
        val discard = view<ImageButton>(R.id.choice_discard)
        fun check(actions: List<ImageButton>) {
            val whole = Rect(0, 0, panel.width, panel.height)
            val tops = mutableSetOf<Int>()
            for (action in actions) {
                val name = action.contentDescription
                assertTrue("$name below 52dp", action.height >= 52 * density && action.width >= 52 * density)
                val box = bounds(action)
                assertTrue("$name outside the panel", whole.contains(box))
                assertFalse("icon-only buttons still carry their words", name.isNullOrBlank())
                assertEquals("$name tooltip", name.toString(), action.tooltipText?.toString())
                tops.add(box.top)
            }
            assertEquals("one row at one height", 1, tops.size)
            val safeBounds = bounds(safe)
            val discardBounds = bounds(discard)
            val apart = maxOf(discardBounds.left - safeBounds.right, discardBounds.top - safeBounds.bottom)
            assertTrue("Discard sits next to the safe action", apart >= 16 * density)
            assertTrue("Discard sits 40dp apart", apart >= 40 * density)
            assertNotSame("Discard has its own (dashed) edge", safe.background.constantState, discard.background.constantState)
            assertTrue(safe.isFocused)
        }
        check(listOf(safe, view(R.id.choice_stop), discard))
        assertEquals("Continue recording plays", R.drawable.ic_play_arrow, shadowOf(safe.drawable).createdFromResId)
        assertEquals("the choice keeps the panel height", recordingHeight, panel.height)
        show(finishingChoice, widthDp)
        check(listOf(safe, discard))
        assertEquals("Keep preparing text shows preparing, not play", R.drawable.ic_marker_preparing,
            shadowOf(safe.drawable).createdFromResId)
    }

    @Test @Config(qualifiers = "w411dp-h891dp-port") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun choiceFitsAtLargeTextInPortrait() = choiceFitsAtLargeText(411)

    @Test @Config(qualifiers = "w411dp-h891dp-port-night") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun choiceFitsAtLargeTextInPortraitDark() = choiceFitsAtLargeText(411)

    @Test @Config(qualifiers = "w960dp-h440dp-land") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun choiceFitsAtLargeTextInLandscape() = choiceFitsAtLargeText(960)

    @Test @Config(qualifiers = "w960dp-h440dp-land-night") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun choiceFitsAtLargeTextInLandscapeDark() = choiceFitsAtLargeText(960)

    @Test @Config(qualifiers = "w960dp-h440dp-land") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun landscapeChoiceTakesTheStageAndKeepsTheHeight() {
        open()
        show(recording, 960)
        val height = panel.height
        show(paused, 960)
        val stage = bounds(view(R.id.stage))
        val choice = bounds(view(R.id.choice))
        assertTrue("choice $choice not in the stage $stage", stage.contains(choice))
        assertEquals("the choice keeps the panel height", height, panel.height)
        show(PanelState(PanelPhase.IDLE), 960)
        assertEquals("the idle panel keeps the panel height", height, panel.height)
    }

    @Test @Config(qualifiers = "w320dp-h320dp-land") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun narrowLandscapePanelKeepsFinishingStatusAndActions() {
        RuntimeEnvironment.setFontScale(2f)
        open()
        show(PanelState(PanelPhase.FINISHING, running = true, finishing = true), 320)
        val status = view<TextView>(R.id.status)
        assertEquals(panel.context.getString(R.string.status_finishing), status.text.toString())
        assertTrue("status squeezed to ${status.width}px", status.width >= status.paint.measureText("Finishing") / 2)
        assertTrue("status clipped", status.height >= status.layout.height + status.compoundPaddingTop + status.compoundPaddingBottom)
        val whole = Rect(0, 0, panel.width, panel.height)
        val mic = view<View>(R.id.microphone)
        for (target in listOf(view<View>(R.id.back), mic, view<View>(R.id.recording_ring))) {
            assertTrue("${target.id} outside the panel", whole.contains(bounds(target)))
        }
        assertTrue(mic.width >= 48 * panel.resources.displayMetrics.density)
    }
}
