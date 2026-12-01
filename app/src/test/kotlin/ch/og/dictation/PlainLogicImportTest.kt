package ch.og.dictation

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Plain logic stays testable on the host: these modules use nothing from Android (`android.`,
 * `androidx.`, `com.google.android.`) except the app's resource ids (`ch.og.dictation.R`). The list
 * only grows (#65); the take package is guarded as a whole, new files included (#84).
 */
class PlainLogicImportTest {
    private val root = File("src/main/kotlin/ch/og/dictation")

    private val plain = listOf(
        "ime/InputSession.kt",
        "recognition/WrittenForm.kt",
        "recognition/Recognizer.kt",
        "recognition/DictationRuntime.kt",
        "recognition/Variant.kt",
        "dictionary/DictionaryStore.kt",
        "history/HistoryRows.kt",
        "history/HistoryTakeOutput.kt",
        "audio/RecordingFeedback.kt",
        "panel/PanelFrame.kt",
    )

    /** An Android package reference outside comments: imports and fully qualified uses alike. */
    private val androidUse = Regex("""(?<![\w.])(?:android|androidx|com\.google\.android)\.[a-z]""")

    private fun offenders(name: String, source: String): List<String> =
        code(source).lines().withIndex()
            .filter { androidUse.containsMatchIn(it.value) }
            .map { "$name:${it.index + 1}: ${it.value.trim()}" }

    @Test fun plainLogicImportsNothingFromAndroid() {
        val offenders = plain.flatMap { name ->
            val file = File(root, name)
            assertTrue("listed plain-logic module missing: $name", file.isFile)
            offenders(name, file.readText())
        }
        assertEquals(emptyList<String>(), offenders)
    }

    /** Every file of the take package, so the take controller and its ports cannot let Android in. */
    @Test fun takePackageUsesNothingFromAndroid() {
        val files = File(root, "take").walkTopDown().filter { it.isFile && it.extension == "kt" }.sortedBy { it.path }.toList()
        assertTrue("take package not found", files.any { it.name == "TakeSession.kt" })
        assertEquals(emptyList<String>(), files.flatMap { offenders(it.relativeTo(root).path, it.readText()) })
    }

    /**
     * Nor through what it uses: no main file it imports, or that one uses in turn (its imports and its own
     * package's declarations), uses Android; resource ids are allowed. Take code itself names no org.json type
     * (Android's, on the phone); the recognizer's own files may read JSON.
     */
    @Test fun takePackageReachesNoAndroidThroughWhatItUses() {
        val sources = root.walkTopDown().filter { it.isFile && it.extension == "kt" }
            .associate { it.relativeTo(root).path to it.readText() }
        val graph = SourceGraph(sources)
        assertTrue("take package not found", "take/TakeController.kt" in sources)
        assertEquals(emptyList<String>(), sources.keys.filter { it.startsWith("take/") }.sorted()
            .mapNotNull { graph.leak(it)?.joinToString(" -> ") })
    }

    @Test fun guardSeesAnAndroidUseThroughAUsedFile() {
        val graph = SourceGraph(mapOf(
            "take/Planted.kt" to "package ch.og.dictation.take\n\nimport ch.og.dictation.audio.Capture\n\nclass Planted(val c: Capture)\n",
            "take/Receipt.kt" to "package ch.og.dictation.take\n\nclass Receipt(val json: org.json.JSONObject)\n",
            "take/Clean.kt" to "package ch.og.dictation.take\n\nimport ch.og.dictation.R\nimport ch.og.dictation.audio.Feedback\n\nclass Clean(val f: Feedback)\n",
            "audio/Capture.kt" to "package ch.og.dictation.audio\n\nclass Capture(val recorder: Recorder = Recorder())\n",
            "audio/Recorder.kt" to "package ch.og.dictation.audio\n\nimport android.media.AudioRecord\n\nclass Recorder\n",
            "audio/Feedback.kt" to "package ch.og.dictation.audio\n\n// Recorder is not used here.\nclass Feedback { fun json() = org.json.JSONObject() }\n",
        ))
        assertEquals(listOf("take/Planted.kt", "audio/Capture.kt", "audio/Recorder.kt"), graph.leak("take/Planted.kt"))
        assertEquals(listOf("take/Receipt.kt"), graph.leak("take/Receipt.kt"))
        assertEquals(null, graph.leak("take/Clean.kt"))
    }

    /**
     * Main sources as a graph: a file uses the files declaring what it imports from the app, and the files of its own
     * package declaring a name it mentions. [leak] is a path to a file that uses Android directly, or org.json in [leak]'s own file.
     */
    private inner class SourceGraph(sources: Map<String, String>) {
        private val stripped = sources.mapValues { (_, source) -> code(source).replace(Regex(""""(?:\\.|[^"\\\n])*""""), "\"\"") }
        private val packageOf = stripped.mapValues { (_, c) -> Regex("""^package ([\w.]+)""", RegexOption.MULTILINE).find(c)?.groupValues?.get(1) ?: "" }
        private val declared: Map<Pair<String, String>, String> = buildMap {
            val declaration = Regex("""^(?:(?:internal|public|data|enum|sealed|abstract|open|inline|const|annotation|value|fun)\s+)*""" +
                """(?:class|object|interface|fun|val|var|typealias)\s+(?:<[^>]*>\s*)?(?:[\w.?<>]+\.)?(\w+)""", RegexOption.MULTILINE)
            for ((file, c) in stripped) for (m in declaration.findAll(c)) putIfAbsent(packageOf.getValue(file) to m.groupValues[1], file)
        }
        private val json = Regex("""(?<![\w.])org\.json\.""")

        private fun uses(file: String): Set<String> {
            val c = stripped.getValue(file)
            val imported = Regex("""^import ch\.og\.dictation\.([\w.]+)""", RegexOption.MULTILINE).findAll(c).map { it.groupValues[1] }
                .filter { it != "R" }.mapNotNull { name ->
                    val owner = listOf("ch.og.dictation", name.substringBeforeLast('.', "")).filter { it.isNotEmpty() }.joinToString(".")
                    declared[owner to name.substringAfterLast('.')]
                }
            val words = Regex("""\b\w+\b""").findAll(c.replace(Regex("""^import .*$""", RegexOption.MULTILINE), "")).map { it.value }.toSet()
            val own = declared.filter { (key, owner) -> key.first == packageOf[file] && owner != file && key.second in words }.values
            return (imported + own).toSortedSet()
        }

        fun leak(file: String, seen: MutableSet<String> = mutableSetOf()): List<String>? {
            val own = seen.isEmpty()
            if (!seen.add(file)) return null
            val c = stripped.getValue(file)
            if (androidUse.containsMatchIn(c) || (own && json.containsMatchIn(c))) return listOf(file)
            return uses(file).firstNotNullOfOrNull { used -> leak(used, seen)?.let { listOf(file) + it } }
        }
    }

    @Test fun guardSeesAnAndroidImport() {
        assertTrue(androidUse.containsMatchIn(code("import android.os.Handler")))
        assertTrue(androidUse.containsMatchIn(code("val c: android.view.inputmethod.InputConnection? = null")))
        assertTrue(!androidUse.containsMatchIn(code("// android.os.Handler is not used\nimport ch.og.dictation.R")))
    }

    @Test fun guardFailsOnAPlantedAndroidxOrGoogleImport() {
        val clean = "package ch.og.dictation.take\n\nimport ch.og.dictation.R\nimport java.util.concurrent.Executor\n"
        assertEquals(emptyList<String>(), offenders("take/Planted.kt", clean))
        assertEquals(listOf("take/Planted.kt:3: import androidx.annotation.MainThread"),
            offenders("take/Planted.kt", "package ch.og.dictation.take\n\nimport androidx.annotation.MainThread\n"))
        assertEquals(listOf("take/Planted.kt:1: import com.google.android.material.button.MaterialButton"),
            offenders("take/Planted.kt", "import com.google.android.material.button.MaterialButton\n"))
        assertEquals(listOf("take/Planted.kt:1: val l: androidx.lifecycle.Lifecycle? = null"),
            offenders("take/Planted.kt", "val l: androidx.lifecycle.Lifecycle? = null"))
        // Other packages that merely end in these names are not Android.
        assertEquals(emptyList<String>(), offenders("take/Planted.kt", "import org.example.android.Thing\nimport org.androidx.Thing\n"))
    }

    /** The editor port is the only main code that writes to or reads from an editor connection (#84). */
    @Test fun onlyTheEditorPortAdapterTalksToTheEditor() {
        val editorCall = Regex("""\.(commitText|getTextBeforeCursor|getTextAfterCursor|getExtractedText|setComposingText|deleteSurroundingText)\(""")
        val users = root.walkTopDown().filter { it.isFile && it.extension == "kt" && editorCall.containsMatchIn(code(it.readText())) }
            .map { it.relativeTo(root).path }.sorted().toList()
        assertEquals(listOf("ime/InputConnectionEditor.kt"), users)
    }

    /** Source with comments blanked (line structure kept); string contents stay, they are rare here. */
    private fun code(source: String): String =
        source.replace(Regex("""/\*.*?\*/""", RegexOption.DOT_MATCHES_ALL)) { m -> m.value.replace(Regex("[^\n]"), " ") }
            .replace(Regex("""//[^\n]*"""), "")
}
