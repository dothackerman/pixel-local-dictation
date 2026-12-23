package ch.og.dictation.takerecord

import org.junit.Assert.assertEquals
import org.junit.Test

class TakeLanguageTest {
    private fun languageOf(vararg texts: String?) = texts.map { TakeLanguage.of(it)?.recorded }

    @Test fun germanDictationIsDe() {
        assertEquals(listOf("de", "de", "de", "de", "de"), languageOf(
            "Ich komme morgen um acht.",
            "Kannst du mir bitte die Datei schicken?",
            "Genau.",
            "Schöne Grüsse",
            "Ich habe den Pull Request für das Backend gemerged, the rest is fine.",
        ))
    }

    @Test fun englishDictationIsEn() {
        assertEquals(listOf("en", "en", "en", "en"), languageOf(
            "I will send it to you tomorrow.",
            "Can you please check the build in Zürich?",
            "Thanks.",
            "I'm on my way",
        ))
    }

    @Test fun textThatShowsNeitherLanguageHasNone() {
        assertEquals(listOf(null, null, null, null, null), languageOf(null, "", "Okay.", "2026", "Quittenmarker Server"))
    }
}
