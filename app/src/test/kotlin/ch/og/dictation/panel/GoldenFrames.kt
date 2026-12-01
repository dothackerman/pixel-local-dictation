package ch.og.dictation.panel

import ch.og.dictation.Golden
import java.io.File
import org.robolectric.RuntimeEnvironment

object GoldenFrames {
    const val RULE = "A differing frame or image stops the work: the owner decides from the BEFORE/AFTER pairs; " +
        "text alone is not accepted."
    private fun images(side: String, scenario: String) = File(PanelImages.GALLERY, "$side/sequences/$scenario")

    fun check(scenario: String, lines: List<String>) {
        val golden = Golden("panel-frames", scenario, lines)
        val expected = golden.expected
        if (golden.matches) {
            images("before", scenario).deleteRecursively()
            images("after", scenario).deleteRecursively()
            return
        }
        val rendered = runCatching {
            PanelImages.write(images("before", scenario), numbered(expected))
            PanelImages.write(images("after", scenario), numbered(lines))
        }.exceptionOrNull()
        throw AssertionError(buildString {
            appendLine("panel-frame sequence of scenario $scenario differs from ${golden.file.path}")
            appendLine("--- golden")
            expected.forEach { appendLine(it) }
            appendLine("+++ this run")
            lines.forEach { appendLine(it) }
            if (rendered == null) appendLine("frames as images: ${images("before", scenario).absolutePath} and ${images("after", scenario).absolutePath}; " +
                "pairs and list: python3 tools/visible_change.py compare")
            else appendLine("frames could not be rendered: $rendered")
            append(RULE)
        })
    }

    private fun numbered(lines: List<String>): List<Pair<String, PanelFrame>> {
        val resources = RuntimeEnvironment.getApplication().resources
        return lines.filter(FrameText::isFrame).mapIndexed { index, line -> "%02d".format(index + 1) to FrameText.frame(line, resources) }
    }
}
