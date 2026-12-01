package ch.og.dictation

import java.io.File

/**
 * One scenario's golden file, `app/src/test/golden/[set]/[scenario].txt`, against the [lines] this
 * run produced. `-PupdateGolden` on the Gradle command line rewrites the file from [lines] first;
 * only when a ticket intends the change. Each golden suite words its own failure.
 */
class Golden(set: String, scenario: String, val lines: List<String>) {
    val file = File(File("src/test/golden", set), "$scenario.txt")
    /** The golden lines; none when the file is missing. */
    val expected: List<String>

    init {
        if (System.getProperty("golden.update") == "true") {
            file.parentFile.mkdirs()
            file.writeText(lines.joinToString("\n", postfix = "\n"))
        }
        expected = if (file.isFile) file.readLines() else emptyList()
    }

    val matches get() = expected == lines

    /** The index of the first line where this run and the golden file differ. */
    fun firstDifference() = (0 until maxOf(expected.size, lines.size)).first { expected.getOrNull(it) != lines.getOrNull(it) }
}
