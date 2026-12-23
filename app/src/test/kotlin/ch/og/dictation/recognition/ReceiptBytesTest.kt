package ch.og.dictation.recognition

import ch.og.dictation.candidateAManifest
import ch.og.dictation.dictionary.DictionaryStore
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [36])
class ReceiptBytesTest {
    private val STREAM = """{"plan_sha256":"a6bd089abb0771615d296f3e125403109d68021697da530116f8a7a086ed4ba6","configuration_sha256":"67055fc48ccd2ba1b8ffd026dc6cd6230238e62dc21cc88aa5b95f47f8d7611b","model_sha256":"bdae7dbc6a196a146a85e9faa5e436a8327cb1868b0655f9f6e642285b41e4fd","dictionary_sha256":"079095f93d7a5a60046f432237a43314788b16d5af762505273e374fde537251","runtime_sha256":"cfe152d57386afe441a76b689327626ce2e5e1948a24506fff7565c80258785e","historical_build_sha256":"4ca9d4b9098d6441496d4e6db5b08ba104046c384ee51b101034e2916d139b38","decision":"owner-accepted-stop-wait-issue-28","baseline":"candidate-a-stream-dictionary","build_sha256":null,"verified":false,"artifacts":{"models\/parakeet-v3-fp32\/encoder.weights":"9a22d372c51455c34f13405da2520baefb7125bd16981397561423ed32d24f36","models\/parakeet-v3-fp32\/tokens.txt":"d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d","models\/parakeet-v3-fp32\/encoder.onnx":"2144d185b85e7c75077a19afbd8b77f0cb8daf814844c79f213e68e8fbf5a725","models\/parakeet-v3-fp32\/decoder.onnx":"0ddb1f1bc4ea627a362a9bbe94340ea11538b6aafa9050de42738afe407a8124","models\/parakeet-v3-fp32\/bpe.vocab":"41d5e71b3591642eff088151efd7acd4e750124cc0054c8ba9fa3245187a4804","models\/parakeet-v3-fp32\/joiner.onnx":"7ec8e5f5e3d45f05e828c14567ffec252f50b659537d976d72a6318e047b9fb1","silero_vad.onnx":"9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6","issue11-dictionary.txt":"079095f93d7a5a60046f432237a43314788b16d5af762505273e374fde537251"},"dictionary_binding":"per-stream-v1","tested_configuration_sha256":"b0fe65b5b968c4efae5f5f11518f86ff7e890768a8c0b57425e6485d750cbc12"}"""
    private val EDITED = """{"plan_sha256":"a6bd089abb0771615d296f3e125403109d68021697da530116f8a7a086ed4ba6","configuration_sha256":"20a90a161c7ef0ad363d0283a5528f190d74bcbcbf8d823b677cedd13d1d24ad","model_sha256":"bdae7dbc6a196a146a85e9faa5e436a8327cb1868b0655f9f6e642285b41e4fd","dictionary_sha256":"fc3703d1714d9ba3cbaa119db13df3dc0ff1b2889c34ae529d1c2ef362bb387f","runtime_sha256":"cfe152d57386afe441a76b689327626ce2e5e1948a24506fff7565c80258785e","historical_build_sha256":"4ca9d4b9098d6441496d4e6db5b08ba104046c384ee51b101034e2916d139b38","decision":"owner-accepted-stop-wait-issue-28","baseline":"candidate-a-user-dictionary","build_sha256":null,"verified":false,"artifacts":{"models\/parakeet-v3-fp32\/encoder.weights":"9a22d372c51455c34f13405da2520baefb7125bd16981397561423ed32d24f36","models\/parakeet-v3-fp32\/tokens.txt":"d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d","models\/parakeet-v3-fp32\/encoder.onnx":"2144d185b85e7c75077a19afbd8b77f0cb8daf814844c79f213e68e8fbf5a725","models\/parakeet-v3-fp32\/decoder.onnx":"0ddb1f1bc4ea627a362a9bbe94340ea11538b6aafa9050de42738afe407a8124","models\/parakeet-v3-fp32\/bpe.vocab":"41d5e71b3591642eff088151efd7acd4e750124cc0054c8ba9fa3245187a4804","models\/parakeet-v3-fp32\/joiner.onnx":"7ec8e5f5e3d45f05e828c14567ffec252f50b659537d976d72a6318e047b9fb1","silero_vad.onnx":"9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6","issue11-dictionary.txt":"079095f93d7a5a60046f432237a43314788b16d5af762505273e374fde537251"},"dictionary_schema":1,"tested_dictionary_sha256":"079095f93d7a5a60046f432237a43314788b16d5af762505273e374fde537251","accuracy_validated":false,"dictionary_binding":"per-stream-v1","tested_configuration_sha256":"b0fe65b5b968c4efae5f5f11518f86ff7e890768a8c0b57425e6485d750cbc12"}"""

    @Test fun candidateAIdentityKeepsItsBytes() {
        val root = Files.createTempDirectory("receipt-bytes").toFile()
        try {
            val manifest = JSONObject(candidateAManifest())
            File(root, "issue11-dictionary.txt").writeText("Original\n")
            val store = DictionaryStore(File(root, "user"), File(root, "issue11-dictionary.txt"))
            val stream = ProvisionalBaseline.load(root, manifest)!!
            val edited = ProvisionalBaseline.load(root, manifest, store.prepare(listOf("Bärlauch")))!!
            for ((pinned, baseline) in listOf(STREAM to stream, EDITED to edited)) {
                val identity = baseline.receipt()
                assertEquals(pinned, identity.toString())
                identity.json().put("baseline", "handed in by a caller")
                assertEquals(pinned, identity.json().toString())
            }
        } finally { root.deleteRecursively() }
    }
}