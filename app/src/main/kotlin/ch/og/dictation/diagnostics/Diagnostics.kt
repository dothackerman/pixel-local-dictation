package ch.og.dictation.diagnostics

import android.util.Log

object Diagnostics {
    private const val TAG = "Dictation"

    fun log(event: LogEvent, vararg facts: LogFact, failure: Throwable? = null) {
        val priority = when (event.level) {
            LogLevel.INFO -> Log.INFO
            LogLevel.WARN -> Log.WARN
            LogLevel.ERROR -> Log.ERROR
        }
        Log.println(priority, TAG, (listOf(event.name) + facts.map { it.rendered }).joinToString(" "))
        failure?.let { trace(it).forEach { line -> Log.println(priority, TAG, line) } }
    }

    internal fun causes(failure: Throwable): List<Throwable> {
        val chain = mutableListOf<Throwable>()
        var next: Throwable? = failure
        while (next != null && chain.none { it === next }) {
            chain.add(next)
            next = next.cause
        }
        return chain
    }

    private fun trace(failure: Throwable): List<String> = causes(failure).flatMapIndexed { index, cause ->
        listOf((if (index == 0) "" else "Caused by: ") + cause.javaClass.name) + cause.stackTrace.map { "\tat $it" }
    }
}
