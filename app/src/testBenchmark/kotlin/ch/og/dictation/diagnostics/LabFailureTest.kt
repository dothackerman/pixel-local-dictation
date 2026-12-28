package ch.og.dictation.diagnostics

import ch.og.dictation.recognition.ConfigurationRejected
import ch.og.dictation.recognition.ModelFiles
import ch.og.dictation.recognition.Variant
import java.util.concurrent.ExecutionException
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class LabFailureTest {
    private fun assertReportNames(vararg named: String, rejected: () -> Unit) {
        val failure = assertThrows(ConfigurationRejected::class.java) { rejected() }
        val wrapped = ExecutionException(failure)
        for (report in listOf(LabFailure.reason(failure), LabFailure.reason(wrapped), LabFailure.text(wrapped))) {
            for (name in named) assertTrue(report, name in report)
        }
        for (name in named) {
            assertFalse(failure.message, name in failure.message.orEmpty())
            assertFalse(failure.toString(), name in failure.toString())
        }
    }

    private fun variant(json: String, vararg named: String) = assertReportNames(*named) { Variant.parse(json) }

    @Test fun anUnknownKeyIsNamedWithItsSection() = variant("""{"cutting": {"overlap_s": 1}}""", "cutting.overlap_s")

    @Test fun aRetiredSettingIsNamed() {
        variant("""{"runtime": {"lid_pattern": false}}""", "retired", "runtime.lid_pattern")
        variant("""{"qwen3": {"max_total_len": 7}}""", "retired", "qwen3.max_total_len")
    }

    @Test fun anUnsupportedSchemaIsNamed() = variant("""{"schema": 57}""", "schema", "57")

    @Test fun aSectionOrSettingOfTheWrongTypeIsNamed() {
        variant("""{"hotwords": ["x"]}""", "hotwords")
        variant("""{"runtime": {"model_arena": "false"}}""", "runtime.model_arena")
    }

    @Test fun aModelFolderWithoutAUniqueFileIsNamedWithItsStemAndListing() {
        val files = ModelFiles(null, "/lab/model", listOf("encoder-a.onnx", "encoder-b.onnx"))
        assertReportNames("*encoder*.onnx", "/lab/model", "encoder-a.onnx", "encoder-b.onnx") { files.onnx("encoder") }
        assertReportNames("tokens.txt", "/lab/model") { files.tokens() }
        assertReportNames("*.model", "/lab/model") { files.suffixed(".model") }
    }
}
