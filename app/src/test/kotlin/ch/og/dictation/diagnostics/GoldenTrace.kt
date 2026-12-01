package ch.og.dictation.diagnostics

import ch.og.dictation.Golden
import org.json.JSONObject

object GoldenTrace {
    private val perRun = setOf("protocol", "process", "service", "sequence", "ns", "case", "run", "event")
    private val order = listOf("active", "authority", "flag", "view", "take", "rotation", "rotations", "configDiff",
        "handledConfig", "retention")

    fun line(row: JSONObject): String {
        val keys = row.keys().asSequence().filter { it !in perRun }.toList()
        val sorted = order.filter { it in keys } + keys.filter { it !in order }.sorted()
        return (listOf(row.getString("event")) + sorted.map { "$it=${row.get(it)}" }).joinToString(" ")
    }

    fun check(scenario: String, lines: List<String>) {
        val golden = Golden("rotation-trace", scenario, lines)
        if (golden.matches) return
        val expected = golden.expected
        val first = golden.firstDifference()
        throw AssertionError(buildString {
            appendLine("rotation trace of scenario $scenario differs from ${golden.file.path} at line ${first + 1}")
            appendLine("golden:   ${expected.getOrNull(first) ?: "(end)"}")
            appendLine("this run: ${lines.getOrNull(first) ?: "(end)"}")
            appendLine("+++ this run")
            lines.forEach { appendLine(it) }
            append("The golden rotation trace is unchanged by a refactor: same events, same order, same facts.")
        })
    }
}
