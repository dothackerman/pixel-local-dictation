package ch.og.dictation.collectedtake

import org.json.JSONObject

fun interface CollectedTakes {
    fun keep(pcm: ByteArray, transcript: String, takeRecord: JSONObject)
}
