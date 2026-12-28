package ch.og.dictation

import ch.og.dictation.wiring
import ch.og.dictation.collectedtake.CollectedTakeStore
import ch.og.dictation.collectedtake.CollectionGroup
import ch.og.dictation.collectedtake.TAKES_PER_GROUP
import ch.og.dictation.dictionary.DictionaryActivity
import ch.og.dictation.export.Export
import ch.og.dictation.export.ExportOutcome
import ch.og.dictation.history.HistoryActivity
import ch.og.dictation.history.HistoryIo
import android.content.Intent
import android.os.Bundle
import android.text.SpannableString
import android.text.Spanned
import android.text.style.UnderlineSpan
import android.view.View
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import java.util.concurrent.Executors

open class SettingsActivity : AppCompatActivity() {
    private val store by lazy { CollectedTakeStore.of(wiring.storage) }
    private var stored: TextView? = null
    private val exportRun get() = (application as DictationApplication).exportRun
    private val refresh: () -> Unit = { showExport(); showStored(); showOptIn(); offerWaitingDelete() }
    private var question: AlertDialog? = null
    private var offer: AlertDialog? = null
    private var inFront = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.settings)
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.settings_root)) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        findViewById<View>(R.id.open_dictionary).setOnClickListener {
            startActivity(Intent(this, DictionaryActivity::class.java))
        }
        findViewById<View>(R.id.open_history).setOnClickListener {
            startActivity(Intent(this, HistoryActivity::class.java))
        }
        stored = findViewById(R.id.benchmark_stored)
        findViewById<MaterialButton>(R.id.benchmark_delete).apply {
            text = SpannableString(getString(R.string.benchmark_delete)).also {
                it.setSpan(UnderlineSpan(), 0, it.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            setOnClickListener { question = askToDelete(R.string.benchmark_delete_confirm, R.string.cancel) }
        }
        showSwitch()
        findViewById<View>(R.id.export_button).setOnClickListener { exportRun.start(Export(wiring.storage)) }
        exportRun.watch(refresh)
    }

    override fun onDestroy() {
        exportRun.unwatch(refresh, closing = isFinishing)
        question?.dismiss()
        offer?.dismiss()
        super.onDestroy()
    }

    private fun showExport() {
        val outcome = exportRun.outcome
        val text = when {
            exportRun.running -> getString(R.string.export_running)
            outcome is ExportOutcome.Moved -> getString(R.string.export_moved,
                resources.getQuantityString(R.plurals.export_records, outcome.records, outcome.records),
                resources.getQuantityString(R.plurals.export_takes, outcome.takes, outcome.takes))
            outcome == ExportOutcome.Empty -> getString(R.string.export_nothing)
            outcome == ExportOutcome.Failed -> getString(R.string.export_failed)
            else -> null
        }
        findViewById<View>(R.id.export_button).isEnabled = !exportRun.running
        findViewById<View>(R.id.benchmark_delete).isEnabled = !exportRun.running
        findViewById<TextView>(R.id.export_status).apply {
            this.text = text
            visibility = if (text == null) View.GONE else View.VISIBLE
        }
    }

    private fun showSwitch() {
        if (wiring.storage.collectsWithoutOptIn) findViewById<View>(R.id.collect_control).visibility = View.GONE
        findViewById<MaterialSwitch>(R.id.collect_switch).apply {
            isSaveEnabled = false
            isChecked = store.optedIn
            setOnCheckedChangeListener { button, on ->
                if (on == store.optedIn) return@setOnCheckedChangeListener
                store.optedIn = on
                if (store.optedIn != on) button.isChecked = !on
                else exportRun.offerDelete(waiting = !on)
            }
        }
    }

    private fun showOptIn() {
        findViewById<MaterialSwitch>(R.id.collect_switch).isChecked = store.optedIn
    }

    private fun offerWaitingDelete() {
        if (exportRun.running) question?.dismiss()
        if (exportRun.running || !exportRun.deleteOfferWaiting) {
            offer?.dismiss()
            return
        }
        if (!inFront || offer?.isShowing == true) return
        if (store.optedIn || !store.keepsFiles()) exportRun.offerDelete(waiting = false)
        else offer = askToDelete(R.string.collect_off_message, R.string.collect_keep) { exportRun.offerDelete(waiting = false) }
    }

    private fun askToDelete(message: Int, refuse: Int, refused: () -> Unit = {}): AlertDialog =
        MaterialAlertDialogBuilder(this, R.style.ThemeOverlay_Dictation_Dialog_Destructive)
            .setTitle(R.string.benchmark_delete_title)
            .setMessage(message)
            .setNegativeButton(refuse) { _, _ -> refused() }
            .setOnCancelListener { refused() }
            .setPositiveButton(R.string.benchmark_delete) { _, _ ->
                val deleted = store.deleteCollectedTakes()
                exportRun.offerDelete(waiting = false)
                exportRun.forget()
                if (!deleted) stored?.setText(R.string.benchmark_delete_failed)
            }
            .show()

    override fun onResume() {
        super.onResume()
        inFront = true
        refresh()
        showHistoryCount()
        showDictionaryCount()
    }

    override fun onPause() {
        inFront = false
        super.onPause()
    }

    protected open fun historyRoot() = wiring.storage.historyRoot

    private fun showHistoryCount() {
        val row = findViewById<View>(R.id.open_history)
        val countView = findViewById<TextView>(R.id.settings_history_count)
        val root = historyRoot()
        HistoryIo.executor.execute {
            val count = runCatching { HistoryIo.store(root).savedCount() }.getOrDefault(0)
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                countView.text = resources.getQuantityString(R.plurals.settings_history_count, count, count)
                countView.visibility = if (count > 0) View.VISIBLE else View.GONE
                row.contentDescription = if (count > 0) getString(R.string.history_row_with_count, getString(R.string.history_title), count)
                    else getString(R.string.history_title)
            }
        }
    }

    private fun showDictionaryCount() {
        val countView = findViewById<TextView>(R.id.settings_dictionary_count)
        val app = applicationContext
        counts.execute {
            val count = runCatching { app.wiring.engine.dictionaryStore().read().entries.size }.getOrNull()
            runOnUiThread {
                if (isDestroyed || count == null) return@runOnUiThread
                countView.text = resources.getQuantityString(R.plurals.dictionary_count, count, count)
                countView.visibility = View.VISIBLE
            }
        }
    }

    private fun showStored() {
        val count = store.takeCount()
        stored?.text = resources.getQuantityString(R.plurals.benchmark_stored, count, count)
        findViewById<View>(R.id.collect_unreadable).visibility = if (store.stateReadable) View.GONE else View.VISIBLE
        for (group in CollectionGroup.entries) {
            val (view, label) = when (group) {
                CollectionGroup.GERMAN -> R.id.collect_fill_german to R.string.collect_fill_german
                CollectionGroup.ENGLISH -> R.id.collect_fill_english to R.string.collect_fill_english
                CollectionGroup.UNCLEAR -> R.id.collect_fill_unclear to R.string.collect_fill_unclear
            }
            findViewById<TextView>(view).text = getString(label, store.fill(group), TAKES_PER_GROUP)
        }
    }

    private companion object { val counts = Executors.newSingleThreadExecutor() }
}
