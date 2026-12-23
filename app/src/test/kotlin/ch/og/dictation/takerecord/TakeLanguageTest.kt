package ch.og.dictation.takerecord

import org.junit.Assert.assertEquals
import org.junit.Test

class TakeLanguageTest {
    private fun assertEach(expected: String?, vararg texts: String?) =
        assertEquals(texts.map { it to expected }, texts.map { it to TakeLanguage.of(it)?.recorded })

    @Test fun aGermanTakeIsDe() = assertEach("de",
        "Ich komme morgen um acht.",
        "Das ist nicht mein Problem.",
        "Kannst du mir bitte die Datei schicken?",
        "Nein, danke.",
        "Der Pull Request ist gemerged und deployed.",
    )

    @Test fun anEnglishTakeIsEn() = assertEach("en",
        "I will send it to you tomorrow.",
        "Can you check the build in Zürich?",
        "Thank you.",
        "I'm on my way",
        "Ask Jürgen if he has the key.",
    )

    @Test fun aTakeTooShortToTellHasNone() = assertEach(null,
        "Okay.",
        "Genau.",
        "Thanks.",
        "Ja, ja.",
        "No, no.",
        "Bis morgen.",
        "Sounds good.",
        "Schöne Grüsse",
        "To-do.",
    )

    @Test fun aTakeMixingBothLanguagesHasNone() = assertEach(null,
        "Hello Thomas, Termin verschoben",
        "Das Release is on hold.",
        "Ich habe gesagt, it is done.",
        "Please check, das ist wichtig.",
        "Es que no, señor.",
    )

    @Test fun aTakeOfNamesAloneHasNone() = assertEach(null,
        "Call Jürgen.",
        "MIT researchers",
        "Jürgen Müller",
        "Simon and Garfunkel",
        "Bang und Olufsen",
        "Die Hard",
        "Björk, Zoë",
    )

    @Test fun aTakeOfNumbersAloneHasNone() = assertEach(null,
        "2026",
        "42, 17 und 3",
        "Zwölf Uhr dreissig.",
        "Twenty-three.",
        "3.14",
        "",
        null,
    )
}
