package ch.og.dictation.take

import ch.og.dictation.takerecord.TargetApp

class FieldIdentity(
    private val packageName: String?,
    private val fieldId: Int,
    private val inputType: Int,
    private val imeOptions: Int,
    private val hintText: String?,
    private val initialSelStart: Int,
) {
    constructor(packageName: String?, fieldId: Int, typeClass: Int, variation: Int, imeOptions: Int, hintText: String?, initialSelStart: Int) :
        this(packageName, fieldId, (typeClass and EditorBits.TYPE_MASK_CLASS) or (variation and EditorBits.TYPE_MASK_VARIATION),
            imeOptions, hintText, initialSelStart)

    val typeNull: Boolean get() = (inputType and EditorBits.TYPE_MASK_CLASS) == EditorBits.TYPE_NULL
    val selValid: Boolean get() = initialSelStart >= 0
    private val hasId: Boolean get() = fieldId > 0

    fun targetApp(): TargetApp? {
        val asksNotToBeLearned = (imeOptions and EditorBits.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0
        return if (asksNotToBeLearned || EditorRetentionPolicy.classify(inputType, imeOptions).positivelyPrivate) TargetApp.PRIVATE
        else TargetApp.named(packageName)
    }

    fun isSameFieldAs(start: FieldIdentity?): Boolean {
        if (start == null || typeNull || start.typeNull || !selValid || !start.selValid) return false
        if (packageName != start.packageName) return false
        if ((inputType and TYPE_BITS) != (start.inputType and TYPE_BITS)) return false
        if ((imeOptions and NAVIGATION.inv()) != (start.imeOptions and NAVIGATION.inv())) return false
        if ((hintText != null) != (start.hintText != null)) return false
        return when {
            hasId && start.hasId -> fieldId == start.fieldId
            hasId != start.hasId -> false
            else -> hintText == start.hintText
        }
    }

    override fun toString() = "FieldIdentity(typeNull=$typeNull, selValid=$selValid, hasId=$hasId, hasHint=${hintText != null})"

    companion object {
        private const val TYPE_BITS = EditorBits.TYPE_MASK_CLASS or EditorBits.TYPE_MASK_VARIATION
        private const val NAVIGATION = EditorBits.IME_FLAG_NAVIGATE_NEXT or EditorBits.IME_FLAG_NAVIGATE_PREVIOUS
    }
}
