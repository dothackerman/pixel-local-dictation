package ch.og.dictation.diagnostics

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LiveReceiptTest {
    @Test fun theIdentityCarriesTheLabelItsTakeCaptured() {
        val identity = LiveReceipt("the take's recognizer") { JSONObject().put("baseline", "synthetic") }.read()!!
        assertEquals("the take's recognizer", identity.getString("recognizer"))
        assertEquals("synthetic", identity.getString("baseline"))
        assertNull(LiveReceipt("the take's recognizer") { null }.read())
    }
}
