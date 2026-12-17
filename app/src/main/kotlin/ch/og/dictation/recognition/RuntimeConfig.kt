package ch.og.dictation.recognition

import java.io.File

object RuntimeConfig {
    fun provider(v: Variant, model: ModelFiles): String {
        val r = v.runtime
        val arena = r.modelArena
        val pattern = r.modelPattern
        if (arena && pattern) return "cpu"
        require(model.assets == null) { "runtime controls require file-backed benchmark models" }
        val directory = File(model.root()).parentFile!!
        val config = File.createTempFile("session-model-", ".config", directory)
        val lines = mutableListOf("EnableCpuMemArena=${if (arena) 1 else 0}", "EnableMemPattern=${if (pattern) 1 else 0}")
        config.writeText(lines.joinToString("\n", postfix = "\n"))
        return "cpu:${config.absolutePath}"
    }
}
