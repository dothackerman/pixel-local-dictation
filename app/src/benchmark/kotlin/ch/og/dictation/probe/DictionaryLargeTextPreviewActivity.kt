package ch.og.dictation.probe

import ch.og.dictation.dictionary.DictionaryActivity
import android.content.Context
import android.content.res.Configuration
import android.os.Bundle
import android.view.WindowManager
import androidx.appcompat.app.AppCompatDelegate

open class DictionaryLargeTextPreviewActivity : DictionaryActivity() {
    protected open val previewFontScale: Float get() = 1.3f

    class Landscape : DictionaryLargeTextPreviewActivity() {
        override val previewFontScale: Float get() = 2f
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        delegate.localNightMode = AppCompatDelegate.MODE_NIGHT_NO
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }
    override fun attachBaseContext(base: Context) {
        val preview = Configuration(base.resources.configuration).apply {
            fontScale = previewFontScale
            uiMode = (uiMode and Configuration.UI_MODE_NIGHT_MASK.inv()) or Configuration.UI_MODE_NIGHT_NO
        }
        super.attachBaseContext(base.createConfigurationContext(preview))
    }
}
