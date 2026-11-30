package ch.og.dictation.dictionary

import ch.og.dictation.storage.copiedText
import ch.og.dictation.wiring
import android.content.ClipData
import android.content.Context
import android.os.Bundle
import android.util.AttributeSet
import android.view.ActionMode
import android.view.ContentInfo
import android.view.ContextMenu
import android.view.KeyEvent
import android.view.Menu
import android.view.MenuItem
import android.view.accessibility.AccessibilityNodeInfo
import com.google.android.material.textfield.TextInputEditText

/** Native Dictionary editing with the lab's in-app clipboard. */
class DictionaryInput(context: Context, attrs: AttributeSet?) : TextInputEditText(context, attrs) {
    private val storage get() = context.wiring.storage
    private var textActionMode: ActionMode? = null

    init {
        val callback = object : ActionMode.Callback {
            override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                updatePasteItem(menu)
                return true
            }
            override fun onPrepareActionMode(mode: ActionMode, menu: Menu) = updatePasteItem(menu)
            override fun onActionItemClicked(mode: ActionMode, item: MenuItem) = false
            override fun onDestroyActionMode(mode: ActionMode) { if (textActionMode === mode) textActionMode = null }
        }
        customSelectionActionModeCallback = callback
        customInsertionActionModeCallback = callback
    }

    override fun startActionMode(callback: ActionMode.Callback, type: Int): ActionMode? =
        super.startActionMode(callback, type).also { if (type == ActionMode.TYPE_FLOATING) textActionMode = it }

    override fun onTextContextMenuItem(id: Int) = when (id) {
        android.R.id.copy -> copySelection(cut = false)
        android.R.id.cut -> copySelection(cut = true)
        android.R.id.paste, android.R.id.pasteAsPlainText -> paste()
        else -> super.onTextContextMenuItem(id)
    }

    private fun copySelection(cut: Boolean): Boolean {
        val value = text ?: return false
        if (!hasSelection() || (cut && !isEnabled)) return false
        val start = minOf(selectionStart, selectionEnd)
        val end = maxOf(selectionStart, selectionEnd)
        storage.clipboard.copy(value.substring(start, end))
        if (cut) value.delete(start, end)
        textActionMode?.finish()
        return true
    }

    private fun canPasteInApp() = isEnabled && keyListener != null &&
        selectionStart >= 0 && selectionEnd >= 0 && storage.copiedText != null

    private fun paste(): Boolean {
        if (!canPasteInApp()) return false
        val value = storage.copiedText ?: return false
        val clip = ClipData.newPlainText(null, value)
        val content = ContentInfo.Builder(clip, ContentInfo.SOURCE_CLIPBOARD).build()
        return performReceiveContent(content) == null
    }

    override fun onCreateContextMenu(menu: ContextMenu) {
        super.onCreateContextMenu(menu)
        updatePasteItem(menu)
    }

    /** Android populates Paste from the system clipboard. The lab's clipboard holds plain text. */
    private fun updatePasteItem(menu: Menu): Boolean {
        val plainPaste = menu.findItem(android.R.id.pasteAsPlainText)
        if (plainPaste != null) menu.removeItem(plainPaste.itemId)
        val paste = menu.findItem(android.R.id.paste)
        if (!canPasteInApp()) {
            if (paste != null) menu.removeItem(paste.itemId)
            return paste != null || plainPaste != null
        }
        if (paste == null) {
            menu.add(Menu.NONE, android.R.id.paste, Menu.NONE, android.R.string.paste)
                .setAlphabeticShortcut('v')
                .setOnMenuItemClickListener { paste() }
        } else if (paste.isEnabled) return plainPaste != null
        else paste.isEnabled = true
        return true
    }

    override fun onKeyShortcut(keyCode: Int, event: KeyEvent): Boolean =
        if (keyCode == KeyEvent.KEYCODE_V && (event.hasModifiers(KeyEvent.META_CTRL_ON) ||
                event.hasModifiers(KeyEvent.META_CTRL_ON or KeyEvent.META_SHIFT_ON))) paste()
        else super.onKeyShortcut(keyCode, event)

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean =
        if ((keyCode == KeyEvent.KEYCODE_PASTE && event.hasNoModifiers()) ||
            (keyCode == KeyEvent.KEYCODE_INSERT && event.hasModifiers(KeyEvent.META_SHIFT_ON))) paste()
        else super.onKeyDown(keyCode, event)

    override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(info)
        val paste = AccessibilityNodeInfo.AccessibilityAction.ACTION_PASTE
        if (isFocused && canPasteInApp()) info.addAction(paste) else info.removeAction(paste)
    }

    override fun performAccessibilityAction(action: Int, arguments: Bundle?): Boolean =
        if (action == AccessibilityNodeInfo.ACTION_PASTE) isFocused && paste()
        else super.performAccessibilityAction(action, arguments)
}
