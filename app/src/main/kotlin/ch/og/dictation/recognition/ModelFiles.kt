package ch.og.dictation.recognition

import android.content.Context
import android.content.res.AssetManager
import java.io.File

class ModelFiles(val assets: AssetManager?, private val dir: String, private val names: List<String>) {
    companion object {
        fun asset(context: Context, dir: String) = ModelFiles(context.assets, dir, context.assets.list(dir).orEmpty().toList())
        fun dir(dir: File) = ModelFiles(null, dir.absolutePath, dir.list().orEmpty().toList())
    }

    fun onnx(stem: String): String {
        val hits = names.filter { it.contains(stem) && it.endsWith(".onnx") }
        val pick = hits.singleOrNull() ?: hits.singleOrNull { it.contains(".int8.") }
        return "$dir/" + (pick ?: absent("*$stem*.onnx"))
    }

    fun tokens(): String = "$dir/" + (names.singleOrNull { it.endsWith("tokens.txt") } ?: absent("tokens.txt"))
    fun suffixed(suffix: String): String = "$dir/" + (names.singleOrNull { it.endsWith(suffix) } ?: absent("*$suffix"))
    fun file(name: String): String = "$dir/$name"
    fun root(): String = dir

    private fun absent(pattern: String): Nothing =
        throw ConfigurationRejected(Fault.NO_UNIQUE_FILE, listOf(pattern), dir, names)
}
