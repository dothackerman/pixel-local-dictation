package ch.og.dictation.take

enum class EditorRetention {
    ELIGIBLE, PASSWORD, NO_LEARNING, UNCLASSIFIABLE, NO_EDITOR;

    val eligible: Boolean get() = this == ELIGIBLE
    val positivelyPrivate: Boolean get() = this == PASSWORD || this == NO_LEARNING
    val excludesSettledTake: Boolean get() = positivelyPrivate || this == UNCLASSIFIABLE
}

object EditorRetentionPolicy {
    private val passwordVariations = setOf(
        EditorBits.TYPE_TEXT_VARIATION_PASSWORD,
        EditorBits.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD,
        EditorBits.TYPE_TEXT_VARIATION_WEB_PASSWORD,
    )
    private val ordinaryVariations = setOf(
        EditorBits.TYPE_TEXT_VARIATION_NORMAL,
        EditorBits.TYPE_TEXT_VARIATION_SHORT_MESSAGE,
        EditorBits.TYPE_TEXT_VARIATION_LONG_MESSAGE,
        EditorBits.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT,
    )

    fun asksNotToBeLearned(retention: EditorRetention, imeOptions: Int = 0): Boolean =
        retention.positivelyPrivate || (imeOptions and EditorBits.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0

    fun classify(inputType: Int?, imeOptions: Int): EditorRetention {
        if (inputType == null) return EditorRetention.NO_EDITOR
        if ((inputType and EditorBits.TYPE_MASK_CLASS) == EditorBits.TYPE_NULL) return EditorRetention.NO_EDITOR
        val variation = inputType and EditorBits.TYPE_MASK_VARIATION
        val textClass = (inputType and EditorBits.TYPE_MASK_CLASS) == EditorBits.TYPE_CLASS_TEXT
        if (textClass && variation in passwordVariations) return EditorRetention.PASSWORD
        if ((inputType and EditorBits.TYPE_MASK_CLASS) == EditorBits.TYPE_CLASS_NUMBER &&
            variation == EditorBits.TYPE_NUMBER_VARIATION_PASSWORD) return EditorRetention.PASSWORD
        if ((imeOptions and EditorBits.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0) return EditorRetention.NO_LEARNING
        if (!textClass || variation !in ordinaryVariations) return EditorRetention.UNCLASSIFIABLE
        return EditorRetention.ELIGIBLE
    }
}

internal object EditorBits {
    const val TYPE_MASK_CLASS = 0x0000000f
    const val TYPE_MASK_VARIATION = 0x00000ff0
    const val TYPE_NULL = 0x00000000
    const val TYPE_CLASS_TEXT = 0x00000001
    const val TYPE_CLASS_NUMBER = 0x00000002
    const val TYPE_TEXT_VARIATION_NORMAL = 0x00000000
    const val TYPE_TEXT_VARIATION_SHORT_MESSAGE = 0x00000040
    const val TYPE_TEXT_VARIATION_LONG_MESSAGE = 0x00000050
    const val TYPE_TEXT_VARIATION_PASSWORD = 0x00000080
    const val TYPE_TEXT_VARIATION_VISIBLE_PASSWORD = 0x00000090
    const val TYPE_TEXT_VARIATION_WEB_EDIT_TEXT = 0x000000a0
    const val TYPE_TEXT_VARIATION_WEB_PASSWORD = 0x000000e0
    const val TYPE_NUMBER_VARIATION_PASSWORD = 0x00000010
    const val IME_FLAG_NO_PERSONALIZED_LEARNING = 0x01000000
    const val IME_FLAG_NAVIGATE_NEXT = 0x08000000
    const val IME_FLAG_NAVIGATE_PREVIOUS = 0x04000000
}
