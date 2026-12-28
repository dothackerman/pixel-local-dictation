package ch.og.dictation.collectedtake

import ch.og.dictation.takerecord.TakeLanguage
import ch.og.dictation.takerecord.TakeRecordField
import org.json.JSONObject

const val TAKES_PER_GROUP = 300

enum class CollectionGroup {
    GERMAN,
    ENGLISH,
    UNCLEAR,
    ;

    companion object {
        fun of(takeRecord: JSONObject): CollectionGroup = when (takeRecord.opt(TakeRecordField.LANGUAGE.key)) {
            TakeLanguage.DE.recorded -> GERMAN
            TakeLanguage.EN.recorded -> ENGLISH
            else -> UNCLEAR
        }
    }
}
