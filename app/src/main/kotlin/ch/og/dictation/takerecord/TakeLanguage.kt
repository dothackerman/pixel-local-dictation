package ch.og.dictation.takerecord

private val GERMAN = words(
    "und ich der das ist nicht ein eine einen wir du es zu mit auf für auch noch dass aber oder wenn wie bitte dem sind " +
        "habe haben ja nein mir mich dich uns kann kannst jetzt heute morgen schon danke genau von im zum zur bei nur sehr " +
        "doch mal dann hier gerade kein keine werde wird ihr er sie dir euch vielen nach vor aus als den",
)

private val ENGLISH = words(
    "the and is are you i it to of that this with for not we they have has be can please but or if what how my your me " +
        "do does did would should could there here just now thanks thank yes no hello i'm it's don't let's at on from " +
        "about as by he she our their them then than when where why which who today tomorrow",
)

private val WORD = Regex("""[\p{L}'-]+""")

private const val WORDS_THAT_MAKE_IT_CLEAR = 2

private fun words(list: String) = list.split(' ').toSet()

enum class TakeLanguage(val recorded: String) {
    DE("de"),
    EN("en"),
    ;

    companion object {
        fun of(text: String?): TakeLanguage? {
            val said = WORD.findAll(text.orEmpty().lowercase().replace('’', '\'')).map { it.value }.toSet()
            val german = said.count { it in GERMAN }
            val english = said.count { it in ENGLISH }
            return when {
                german >= WORDS_THAT_MAKE_IT_CLEAR && english == 0 -> DE
                english >= WORDS_THAT_MAKE_IT_CLEAR && german == 0 -> EN
                else -> null
            }
        }
    }
}
