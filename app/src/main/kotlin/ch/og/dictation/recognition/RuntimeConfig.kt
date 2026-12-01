package ch.og.dictation.recognition

import java.io.File

object RuntimeConfig {
    fun provider(v: Variant, model: ModelFiles, lid: Boolean = false): String {
        val r = v.runtime
        val arena = if (lid) r.lidArena else r.modelArena
        val pattern = if (lid) r.lidPattern else r.modelPattern
        val webgpu = !lid && r.encoderProvider == "webgpu"
        if (arena && pattern && !webgpu) return "cpu"
        require(model.assets == null) { "runtime controls require file-backed benchmark models" }
        val role = if (lid) "lid" else "model"
        val directory = File(model.root()).parentFile!!
        val config = File.createTempFile("session-$role-", ".config", directory)
        val lines = mutableListOf("EnableCpuMemArena=${if (arena) 1 else 0}", "EnableMemPattern=${if (pattern) 1 else 0}")
        if (webgpu) lines += "Dictation.EncoderProvider=webgpu"
        if (webgpu && r.placementLog) lines += "LogSeverityLevel=0"
        config.writeText(lines.joinToString("\n", postfix = "\n"))
        return "cpu:${config.absolutePath}"
    }
}
