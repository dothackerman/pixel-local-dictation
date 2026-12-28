package ch.og.dictation.storage

import ch.og.dictation.take.idleMain
import ch.og.dictation.R
import ch.og.dictation.SettingsActivity
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.wiring
import com.google.android.material.materialswitch.MaterialSwitch
import android.content.DialogInterface
import android.graphics.Bitmap
import android.graphics.Canvas
import com.google.android.material.R as MaterialR
import com.google.android.material.color.MaterialColors
import android.os.Looper
import android.view.View
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import java.io.File
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowDialog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class ReleaseSettingsTest {
    class Page : SettingsActivity() {
        override fun onCreate(savedInstanceState: android.os.Bundle?) {
            setTheme(R.style.Theme_Dictation)
            super.onCreate(savedInstanceState)
        }
    }
    private val app get() = RuntimeEnvironment.getApplication()
    private val earlier get() = File(app.filesDir, "benchmark")
    private val recordings get() = File(app.noBackupFilesDir, "benchmark")

    @Before fun anEarlierBuildLeftTheSwitchOnAndTwoRecordings() {
        app.getSharedPreferences("settings", 0).edit().putBoolean("benchmark", true).commit()
        earlier.mkdirs()
        for (name in listOf("20261001-080000-000", "20261002-080000-000")) {
            File(earlier, "$name.wav").writeBytes(ByteArray(44))
            File(earlier, "$name.json").writeText("{}")
        }
        startTheProcess()
    }
    @After fun clean() { earlier.setWritable(true); earlier.deleteRecursively(); recordings.deleteRecursively(); ShadowDialog.reset() }

    private fun open(): Page = Robolectric.buildActivity(Page::class.java).create().start().resume().visible().get()

    private fun Page.switch() = findViewById<MaterialSwitch>(R.id.collect_switch)

    private fun Page.text(id: Int) = findViewById<TextView>(id).text.toString()

    private fun Page.fills() = listOf(text(R.id.collect_fill_german), text(R.id.collect_fill_english), text(R.id.collect_fill_unclear))

    private fun idle() = idleMain()

    private fun store() = CollectedTakeStore.of(app.wiring.storage)

    private fun optedIn() = store().optedIn

    private fun obstructTheState() = assertTrue(File(app.noBackupFilesDir, "collected-takes.xml.part").mkdirs())

    private fun offer(): AlertDialog? = (ShadowDialog.getLatestDialog() as AlertDialog?)?.takeIf { it.isShowing }

    @Test fun theOwnersSwitchIsOffUntilTheOwnerTurnsItOnWhateverTheOldSettingSays() {
        val page = open()
        assertTrue(page.switch().isShown)
        assertEquals("Collect takes for development", page.switch().text.toString())
        assertFalse(page.switch().isChecked)
        assertFalse(optedIn())
        page.switch().performClick()
        idle()
        assertTrue(optedIn())
        assertNull("turning it on asks nothing", offer())
        assertTrue(open().switch().isChecked)
        assertTrue("the earlier build's setting is left as it was", app.getSharedPreferences("settings", 0).getBoolean("benchmark", false))
    }

    @Test fun turningItOffOffersToDeleteWhatIsKeptAndKeepingIsTheOtherAnswer() {
        store().optedIn = true
        app.wiring.storage.collectionState.setNumber(CollectionGroup.GERMAN.name, 2)
        val page = open()
        page.switch().performClick()
        idle()
        assertFalse(optedIn())
        assertEquals("nothing is deleted unasked", 4, recordings.list()!!.size)
        val keep = offer()!!.getButton(DialogInterface.BUTTON_NEGATIVE)
        assertEquals("Keep", keep.text.toString())
        keep.performClick()
        idle()
        assertEquals(4, recordings.list()!!.size)
        assertEquals("German: 2 of 300", page.text(R.id.collect_fill_german))
        page.switch().performClick()
        page.switch().performClick()
        idle()
        offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
        assertFalse(recordings.exists())
        assertEquals("German: 0 of 300", page.text(R.id.collect_fill_german))
    }

    @Test fun turningItOffWithNothingKeptOffersNothing() {
        recordings.deleteRecursively()
        store().optedIn = true
        val page = open()
        page.switch().performClick()
        idle()
        assertFalse(optedIn())
        assertNull(offer())
    }

    @Test @Config(qualifiers = "xxhdpi") @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun theSwitchIsTheSquareTrackWithAnInsetThumb() {
        val switch = open().switch()
        val dp = app.resources.displayMetrics.density
        fun color(attr: Int) = MaterialColors.getColor(switch, attr)
        for (checked in listOf(false, true)) {
            switch.setOnCheckedChangeListener(null)
            switch.isChecked = checked
            switch.jumpDrawablesToCurrentState()
            switch.measure(View.MeasureSpec.makeMeasureSpec(switch.width, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(switch.height, View.MeasureSpec.EXACTLY))
            switch.layout(switch.left, switch.top, switch.right, switch.bottom)
            val bitmap = Bitmap.createBitmap(switch.width, switch.height, Bitmap.Config.ARGB_8888)
            switch.draw(Canvas(bitmap))
            val track = switch.trackDrawable!!.bounds
            assertEquals("track width, checked=$checked", (52 * dp).toInt(), track.width())
            assertEquals("track height, checked=$checked", (32 * dp).toInt(), track.height())
            val thumbX = if (checked) track.right - (16 * dp).toInt() else track.left + (16 * dp).toInt()
            val (fill, thumb) = if (checked) color(MaterialR.attr.colorSecondary) to color(MaterialR.attr.colorOnSecondary)
                else color(MaterialR.attr.colorSurfaceContainerHigh) to color(MaterialR.attr.colorOutline)
            assertEquals("thumb, checked=$checked", Integer.toHexString(thumb), Integer.toHexString(bitmap.getPixel(thumbX, track.centerY())))
            assertEquals("track above the thumb, checked=$checked", Integer.toHexString(fill), Integer.toHexString(bitmap.getPixel(thumbX, track.top + (4 * dp).toInt())))
        }
        assertTrue(switch.paddingTop >= (12 * dp).toInt() && switch.paddingBottom >= (12 * dp).toInt())
    }

    @Test @Config(qualifiers = "xxhdpi")
    fun theSwitchRowIsAsTallAndAsInsetAsTheOtherRows() {
        val switch = open().switch()
        val dp = app.resources.displayMetrics.density
        assertTrue("${switch.height}", switch.height >= (64 * dp).toInt())
        assertEquals((24 * dp).toInt(), switch.paddingStart)
        assertEquals((24 * dp).toInt(), switch.paddingEnd)
    }

    @Test fun aSwitchThatCannotBeStoredShowsWhatIsStored() {
        store().optedIn = true
        val page = open()
        obstructTheState()
        page.switch().performClick()
        idle()
        assertTrue(optedIn())
        assertTrue(page.switch().isChecked)
        assertNull(offer())
    }

    @Test fun aDeleteThatCannotResetTheFillLevelsIsShownAsFailed() {
        app.wiring.storage.collectionState.setNumber(CollectionGroup.GERMAN.name, 2)
        val page = open()
        obstructTheState()
        page.findViewById<View>(R.id.benchmark_delete).performClick()
        idle()
        offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
        assertEquals(app.getString(R.string.benchmark_delete_failed), page.text(R.id.benchmark_stored))
        assertEquals("German: 2 of 300", page.text(R.id.collect_fill_german))
        assertFalse(recordings.exists())
    }

    @Test fun settingsOpensOnAStateThatCannotBeReadSaysCollectionIsOffAndADeleteRepairsIt() {
        for ((case, spoil) in unreadableStates) {
            store().optedIn = true
            spoil(stateFile)
            val page = open()
            val notice = page.findViewById<View>(R.id.collect_unreadable)
            assertFalse(case, page.switch().isChecked)
            assertEquals(case, View.VISIBLE, notice.visibility)
            page.switch().performClick()
            idle()
            assertFalse("$case: it cannot be turned on over an unread state", page.switch().isChecked)
            assertNull(case, offer())
            page.findViewById<View>(R.id.benchmark_delete).performClick()
            idle()
            offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
            idle()
            assertEquals(case, View.GONE, notice.visibility)
            assertEquals(case, "German: 0 of 300", page.text(R.id.collect_fill_german))
            assertFalse(case, page.switch().isChecked)
            page.switch().performClick()
            idle()
            assertTrue(case, optedIn())
            store().optedIn = false
        }
    }

    @Test fun aDeleteThatCannotRemoveWhatAnEarlierBuildLeftIsShownAsFailed() {
        earlier.mkdirs()
        File(earlier, "20261003-080000-000.wav").writeBytes(ByteArray(44))
        assertTrue(earlier.setWritable(false))
        val page = open()
        page.findViewById<View>(R.id.benchmark_delete).performClick()
        idle()
        offer()!!.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        idle()
        assertEquals(app.getString(R.string.benchmark_delete_failed), page.text(R.id.benchmark_stored))
    }

    @Test fun settingsShowsHowFullEachLanguageGroupIs() {
        val counts = app.wiring.storage.collectionState
        counts.setNumber(CollectionGroup.GERMAN.name, 12)
        counts.setNumber(CollectionGroup.ENGLISH.name, 300)
        assertEquals(listOf("German: 12 of 300", "English: 300 of 300", "Unclear language: 0 of 300"), open().fills())
    }

    @Test fun theDeleteControlCountsAndDeletesTheOldRecordings() {
        val page = open()
        val stored = page.findViewById<TextView>(R.id.benchmark_stored)
        assertEquals(app.resources.getQuantityString(R.plurals.benchmark_stored, 2, 2), stored.text.toString())
        val delete = page.findViewById<View>(R.id.benchmark_delete)
        assertEquals(app.getString(R.string.benchmark_delete), (delete as TextView).text.toString())
        delete.performClick()
        shadowOf(Looper.getMainLooper()).idle()
        val dialog = ShadowDialog.getLatestDialog() as AlertDialog
        assertNotNull(dialog)
        assertEquals(4, recordings.list()!!.size)
        dialog.getButton(DialogInterface.BUTTON_POSITIVE).performClick()
        shadowOf(Looper.getMainLooper()).idle()
        assertFalse(recordings.exists())
        assertEquals(app.resources.getQuantityString(R.plurals.benchmark_stored, 0, 0), stored.text.toString())
    }
}
