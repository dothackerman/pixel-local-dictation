package ch.og.dictation.storage

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.SharedPreferences
import java.io.File
import java.util.Properties

interface Preferences {
    fun flag(key: String): Boolean
    fun setFlag(key: String, on: Boolean)
    fun names(key: String): Set<String>
    fun setNames(key: String, names: Set<String>)
}

fun interface Clipboard {
    fun copy(text: String)
}

class Storage private constructor(
    private val files: File,
    noBackup: File,
    private val preferences: (String) -> Preferences,
    system: Clipboard,
) {
    val historyRoot: File = File(noBackup, "history")

    val takeRecordsRoot: File = File(noBackup, "take-records")

    val dictionaryRoot: File get() = File(files, "dictionary")

    val historyNotices: Preferences get() = preferences("history_notices")

    val settings: Preferences get() = preferences("settings")

    val clipboard: Clipboard = copyTarget(system)

    val recordingsRoot: File get() = File(files, "benchmark")

    val savesRecordings: Boolean get() = SAVES_RECORDINGS

    val labFolder: File get() = File(files, "lab")

    companion object {
        fun forApp(context: Context) = context.applicationContext.let { app ->
            Storage(app.filesDir, app.noBackupFilesDir,
                { name -> AndroidPreferences(app.getSharedPreferences(name, Context.MODE_PRIVATE)) },
                { text -> (app.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
                    .setPrimaryClip(ClipData.newPlainText("Transcript", text)) })
        }

        fun under(base: File) = Storage(File(base, "files"), File(base, "no_backup"),
            { name -> FilePreferences(File(base, "shared_prefs/$name.xml")) },
            { text -> runCatching { base.mkdirs(); File(base, "clipboard").writeText(text) } })
    }
}

private class AndroidPreferences(private val prefs: SharedPreferences) : Preferences {
    override fun flag(key: String) = prefs.getBoolean(key, false)
    override fun setFlag(key: String, on: Boolean) = prefs.edit().putBoolean(key, on).apply()
    override fun names(key: String): Set<String> = prefs.getStringSet(key, emptySet())?.toSet() ?: emptySet()
    override fun setNames(key: String, names: Set<String>) { prefs.edit().putStringSet(key, names).commit() }
}

private class FilePreferences(private val file: File) : Preferences {
    private fun read() = Properties().apply { if (file.isFile) file.inputStream().use(::loadFromXML) }
    private fun write(key: String, value: String) = synchronized(lock) {
        runCatching {
            val all = read().apply { setProperty(key, value) }
            file.parentFile?.mkdirs()
            file.outputStream().use { all.storeToXML(it, null) }
        }
        Unit
    }
    override fun flag(key: String) = read().getProperty(key) == "true"
    override fun setFlag(key: String, on: Boolean) = write(key, on.toString())
    override fun names(key: String) = read().getProperty(key).orEmpty().split('\n').filterTo(linkedSetOf()) { it.isNotEmpty() }
    override fun setNames(key: String, names: Set<String>) = write(key, names.joinToString("\n"))
    private companion object { val lock = Any() }
}
