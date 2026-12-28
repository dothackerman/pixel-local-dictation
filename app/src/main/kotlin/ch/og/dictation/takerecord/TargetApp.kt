package ch.og.dictation.takerecord

private val PACKAGE_NAME = Regex("""[A-Za-z]\w*(\.[A-Za-z]\w*)+""")

class TargetApp private constructor(val recorded: String) {
    companion object {
        val PRIVATE = TargetApp("private")

        fun named(packageName: String?): TargetApp? =
            packageName?.takeIf(PACKAGE_NAME::matches)?.let(::TargetApp)
    }
}
