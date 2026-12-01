package ch.og.dictation

import java.io.File

class Golden(set: String, scenario: String, val lines: List<String>) {
    val file = File(File("src/test/golden", set), "$scenario.txt")
    val expected: List<String>

    init {
        if (System.getProperty("golden.update") == "true") {
            file.parentFile.mkdirs()
            file.writeText(lines.joinToString("\n", postfix = "\n"))
        }
        expected = if (file.isFile) file.readLines() else emptyList()
    }

    val matches get() = expected == lines

    fun firstDifference() = (0 until maxOf(expected.size, lines.size)).first { expected.getOrNull(it) != lines.getOrNull(it) }
}
