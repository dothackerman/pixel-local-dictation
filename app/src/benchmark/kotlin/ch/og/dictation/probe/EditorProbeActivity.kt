package ch.og.dictation.probe

import ch.og.dictation.wiring
import ch.og.dictation.diagnostics.EditorRow
import ch.og.dictation.diagnostics.LabReceipts
import ch.og.dictation.history.message
import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Choreographer
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsAnimation
import android.view.WindowManager
import android.graphics.Insets
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.TextView
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicReference

class EditorProbeActivity : Activity(), Choreographer.FrameCallback {
    companion object {
        const val EXTRA_ANIMATION_CALLBACK = "ch.og.dictation.editorAnimationCallback"
    }

    data class Receipt(val geometryRows: Int, val sawIme: Boolean, val reason: String, val failure: String?)

    val receipt = CompletableFuture<Receipt>()
    private val writer = Executors.newSingleThreadExecutor { Thread(it, "editor-geometry") }
    private val writeFailure = AtomicReference<String?>(null)
    private val handler = Handler(Looper.getMainLooper())
    private val startNs = System.nanoTime()
    private val durationMs = 90_000L
    private val maxRows = 4096
    private lateinit var root: FrameLayout
    private lateinit var editor: EditText
    private var lastGeometry: EditorValues.Geometry? = null
    private var geometryRows = 0
    private var observationRows = 0
    private var animationCallback = false
    private val animations = mutableMapOf<WindowInsetsAnimation, Int>()
    private var nextAnimation = 0
    private var sawIme = false
    private var finished = false
    private var requestedKeyboard = false
    private val deadline = Runnable { stop(EditorStop.DURATION) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        animationCallback = intent.getBooleanExtra(EXTRA_ANIMATION_CALLBACK, false)
        root = FrameLayout(this)
        if (animationCallback) installAnimationCallback()
        val instructions = TextView(this).apply {
            text = "Geometry probe · 90 seconds\nTap keyboard mic, then Cancel. Do this twice total.\nNo typing needed. Keep this editor open."
            setPadding(dp(16), dp(48), dp(16), dp(16))
        }
        root.addView(instructions, FrameLayout.LayoutParams(-1, -2, Gravity.TOP))
        editor = EditText(this).apply {
            hint = "Focus here; use current keyboard microphone"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
            gravity = Gravity.TOP
        }
        root.addView(editor, FrameLayout.LayoutParams(-1, dp(120), Gravity.TOP).apply {
            setMargins(dp(16), dp(160), dp(16), 0)
        })
        setContentView(root)
        enqueue(EditorValues.Start(durationMs, maxRows))
        editor.requestFocus()
        Choreographer.getInstance().postFrameCallback(this)
        handler.postDelayed(deadline, durationMs)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus && !requestedKeyboard && !finished) {
            requestedKeyboard = true
            editor.post {
                if (!finished) getSystemService(InputMethodManager::class.java)
                    .showSoftInput(editor, InputMethodManager.SHOW_IMPLICIT)
            }
        }
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    override fun doFrame(frameTimeNanos: Long) {
        if (finished) return
        if (System.nanoTime() - startNs >= durationMs * 1_000_000) {
            stop(EditorStop.DURATION)
            return
        }
        val insets = root.rootWindowInsets
        if (root.isLaidOut && editor.isLaidOut && insets != null) {
            val ime = insets.getInsets(WindowInsets.Type.ime())
            val visible = insets.isVisible(WindowInsets.Type.ime())
            sawIme = sawIme || visible
            val geometry = EditorValues.Geometry(visible, edges(ime), bounds(window.decorView), bounds(root), bounds(editor))
            if (geometry != lastGeometry) {
                lastGeometry = geometry
                geometryRows++
                record(geometry)
                if (finished) return
            }
        }
        Choreographer.getInstance().postFrameCallback(this)
    }

    private fun installAnimationCallback() {
        root.setWindowInsetsAnimationCallback(object : WindowInsetsAnimation.Callback(DISPATCH_MODE_CONTINUE_ON_SUBTREE) {
            override fun onPrepare(animation: WindowInsetsAnimation) {
                animationRow(EditorPhase.ANIMATION_PREPARE, animation)
            }

            override fun onStart(animation: WindowInsetsAnimation, bounds: WindowInsetsAnimation.Bounds): WindowInsetsAnimation.Bounds {
                animationRow(EditorPhase.ANIMATION_START, animation,
                    lower = edges(bounds.lowerBound), upper = edges(bounds.upperBound))
                return bounds
            }

            override fun onProgress(insets: WindowInsets, runningAnimations: MutableList<WindowInsetsAnimation>): WindowInsets {
                for (animation in runningAnimations) animationRow(EditorPhase.ANIMATION_PROGRESS, animation,
                    ime = edges(insets.getInsets(WindowInsets.Type.ime())))
                return insets
            }

            override fun onEnd(animation: WindowInsetsAnimation) {
                animationRow(EditorPhase.ANIMATION_END, animation)
                animations.remove(animation)
            }
        })
    }

    private fun edges(insets: Insets) = Edges(insets.left, insets.top, insets.right, insets.bottom)

    private fun animationRow(phase: EditorPhase, animation: WindowInsetsAnimation,
                             lower: Edges? = null, upper: Edges? = null, ime: Edges? = null) {
        if (finished || animation.typeMask and WindowInsets.Type.ime() == 0) return
        val number = animations.getOrPut(animation) { ++nextAnimation }
        record(EditorValues.Animation(phase, number, animation.typeMask, animation.durationMillis,
            animation.fraction, animation.interpolatedFraction, lower, upper, ime))
    }

    private fun record(values: EditorValues) {
        observationRows++
        enqueue(values)
        if (observationRows >= maxRows) stop(EditorStop.ROWS)
    }

    private fun bounds(view: View): Bounds {
        val position = IntArray(2)
        view.getLocationOnScreen(position)
        return Bounds(position[0], position[1], view.width, view.height)
    }

    private fun enqueue(values: EditorValues) {
        val row = EditorRow(startNs, System.nanoTime(), animationCallback, values)
        writer.execute {
            if (writeFailure.get() == null && !LabReceipts.append(File(wiring.storage.labFolder, "editor-geometry.jsonl"), row))
                writeFailure.compareAndSet(null, "write failed; LabReceipts logged the cause")
        }
    }

    private fun stop(reason: EditorStop) {
        if (finished) return
        finished = true
        handler.removeCallbacks(deadline)
        Choreographer.getInstance().removeFrameCallback(this)
        enqueue(EditorValues.End(reason, geometryRows, observationRows, sawIme))
        val rows = geometryRows
        val visible = sawIme
        writer.execute { receipt.complete(Receipt(rows, visible, reason.wire, writeFailure.get())) }
        writer.shutdown()
    }

    override fun onDestroy() {
        stop(EditorStop.DESTROYED)
        super.onDestroy()
    }
}