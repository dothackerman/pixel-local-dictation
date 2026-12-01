package ch.og.dictation.panel

import ch.og.dictation.R
import ch.og.dictation.audio.RecordingFeedback
import android.annotation.SuppressLint
import android.content.res.ColorStateList
import android.graphics.drawable.Drawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ImageView
import android.widget.TextView
import androidx.appcompat.widget.TooltipCompat
import kotlin.math.roundToInt

private const val PREVIEW_LINES = 3

@Volatile internal var onPanelFrame: ((frame: PanelFrame, fresh: Boolean) -> Unit)? = null

fun renderPanel(panel: View, frame: PanelFrame, shown: PanelFrame?, feedback: RecordingFeedback?): PanelFrame {
    val ring = panel.findViewById<RecordingRingView>(R.id.recording_ring)
    val ringTarget = if (frame.ringLive) feedback else null
    if (ring != null && ring.following !== ringTarget) ring.follow(ringTarget)
    if (frame == shown) return frame
    onPanelFrame?.invoke(frame, shown == null)
    val preview = panel.findViewById<TextView>(R.id.preview)
    if (shown != null && frame == shown.copy(preview = frame.preview)) {
        preview?.let { bindPreview(it, frame.preview) }
        return frame
    }
    val context = panel.context
    val resources = context.resources
    val open = frame.choice
    val held = frame.held
    val overStage = resources.getBoolean(R.bool.panel_choice_over_stage)

    panel.findViewById<TextView>(R.id.status)?.setText(frame.status)
    panel.findViewById<View>(R.id.benchmark_banner)?.visibility = if (frame.banner) View.VISIBLE else View.GONE
    val notice = panel.findViewById<TextView>(R.id.retention_notice)
    notice?.let { bindNotice(it, frame.notice) }
    preview?.let { bindPreview(it, frame.preview) }

    val choice = panel.findViewById<View>(R.id.choice)
    choice?.visibility = if (open != null || held) View.VISIBLE else View.GONE
    val safe = panel.findViewById<ImageButton>(R.id.choice_safe)
    val safeLabel = context.getString(when {
        held -> R.string.copy_text
        open == PanelChoice.FINISHING -> R.string.keep_finishing
        else -> R.string.continue_recording
    })
    safe?.contentDescription = safeLabel
    safe?.setImageResource(when {
        held -> R.drawable.ic_content_copy
        open == PanelChoice.FINISHING -> R.drawable.ic_marker_preparing
        else -> R.drawable.ic_play_arrow
    })
    safe?.let {
        it.setBackgroundResource(R.drawable.choice_continue)
        it.imageTintList = ColorStateList.valueOf(com.google.android.material.color.MaterialColors.getColor(
            it, com.google.android.material.R.attr.colorOnPrimary))
    }
    safe?.let { TooltipCompat.setTooltipText(it, if (held) null else safeLabel) }
    panel.findViewById<View>(R.id.choice_stop)?.let {
        it.visibility = if (open == PanelChoice.RECORDING) View.VISIBLE else View.GONE
        TooltipCompat.setTooltipText(it, it.contentDescription)
    }
    panel.findViewById<View>(R.id.choice_discard)?.let {
        it.contentDescription = context.getString(if (held) R.string.discard_text else R.string.discard_take)
        TooltipCompat.setTooltipText(it, it.contentDescription)
    }

    if (!overStage && choice is LinearLayout) placeChoice(panel, choice, inStage = held)
    val yields = resources.getBoolean(R.bool.panel_preview_yields_to_notice)
    val lines = when {
        !overStage -> if (held || (frame.notice != null && yields)) PREVIEW_LINES - 1 else PREVIEW_LINES
        yields -> if (frame.notice != null) PREVIEW_LINES - 1 else PREVIEW_LINES
        else -> null
    }
    if (lines != null) preview?.let { it.minLines = lines; it.maxLines = lines }

    val covered = open != null || held
    val disk = if (covered || frame.preparing) View.INVISIBLE else View.VISIBLE
    ring?.visibility = disk
    if (frame.ringLive) ring?.invalidate()
    panel.findViewById<ImageButton>(R.id.microphone)?.apply {
        visibility = disk
        setImageResource(if (frame.stopGlyph) R.drawable.ic_stop else R.drawable.ic_mic)
        isEnabled = frame.microphoneEnabled
        contentDescription = context.getString(frame.microphoneLabel)
    }
    panel.findViewById<View>(R.id.processing)?.visibility = if (frame.preparing && !covered) View.VISIBLE else View.GONE
    preview?.visibility = when {
        !covered || held -> View.VISIBLE
        overStage -> View.VISIBLE
        else -> View.GONE
    }
    panel.findViewById<ImageView>(R.id.status_marker)?.apply {
        visibility = if (held || (frame.unableToInsert && open == null)) View.VISIBLE else View.GONE
        if (frame.unableToInsert || held) setImageResource(if (frame.uncertain) R.drawable.ic_marker_uncertain else R.drawable.ic_marker_not_inserted)
    }
    panel.findViewById<View>(R.id.back)?.contentDescription = context.getString(frame.backLabel)
    if ((open != null || held) && safe != null) {
        safe.isFocusableInTouchMode = true
        safe.requestFocus()
        safe.sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_VIEW_FOCUSED)
    }
    return frame
}

@SuppressLint("ResourceType")
private fun bindNotice(view: TextView, message: Int?) {
    if (message == null) view.text = "" else view.setText(message)
    view.visibility = if (message == null) View.GONE else View.VISIBLE
    val lock = view.compoundDrawablesRelative[0]
        ?: Drawable.createFromXml(view.resources, view.resources.getXml(R.drawable.ic_lock), view.context.theme)
    val size = (view.textSize * 16 / 14).roundToInt()
    lock.setBounds(0, 0, size, size)
    view.setCompoundDrawablesRelative(lock, null, null, null)
}

private class ChoiceHome(val parent: ViewGroup, val index: Int, val params: ViewGroup.LayoutParams)

private fun placeChoice(panel: View, choice: LinearLayout, inStage: Boolean) {
    val stage = panel.findViewById<ViewGroup>(R.id.stage) ?: return
    val home = (choice.getTag(R.id.choice) as? ChoiceHome)
        ?: ChoiceHome(choice.parent as ViewGroup, (choice.parent as ViewGroup).indexOfChild(choice), choice.layoutParams)
            .also { choice.setTag(R.id.choice, it) }
    val target = if (inStage) stage else home.parent
    if (choice.parent !== target) {
        (choice.parent as ViewGroup).removeView(choice)
        if (inStage) stage.addView(choice, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER))
        else home.parent.addView(choice, home.index, home.params)
    }
    choice.orientation = if (inStage) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
    choice.findViewById<View>(R.id.choice_gap)?.visibility = if (inStage) View.GONE else View.VISIBLE
}

internal fun bindPreview(view: TextView, text: CharSequence) {
    if (view.getTag(R.id.preview) == null) {
        view.setTag(R.id.preview, true)
        view.addOnLayoutChangeListener { v, _, _, _, _, _, _, _, _ -> showEnd(v as TextView) }
    }
    view.text = text
    showEnd(view)
}

private fun showEnd(view: TextView) {
    val layout = view.layout ?: return
    val box = view.height - view.compoundPaddingTop - view.compoundPaddingBottom
    if (layout.lineCount == 0 || box <= 0) return
    val bottom = layout.getLineBottom(layout.lineCount - 1)
    var first = layout.lineCount - 1
    while (first > 0 && bottom - layout.getLineTop(first - 1) <= box) first--
    view.scrollTo(0, layout.getLineTop(first))
}
