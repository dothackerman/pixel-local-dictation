package ch.og.dictation.storage

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.SharedPreferences
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.Properties

interface Preferences {
    fun flag(key: String): Boolean
    fun setFlag(key: String, on: Boolean)
    fun names(key: String): Set<String>
    fun setNames(key: String, names: Set<String>)
    fun number(key: String): Int
    fun setNumber(key: String, value: Int): Boolean
    val readable: Boolean get() = true
    fun discardUnreadable(): Boolean = true
}

fun interface Clipboard {
    fun copy(text: String)
}

class Storage private constructor(
    private val files: File,
    private val noBackup: File,
    private val preferences: (String) -> Preferences,
    private val external: () -> File?,
    system: Clipboard,
) {
    val historyRoot: File = File(noBackup, "history")

    val takeRecordsRoot: File = File(noBackup, "take-records")

    val exportRoot: File? get() = external()?.let { File(it, "export") }

    val dictionaryRoot: File get() = File(files, "dictionary")

    val historyNotices: Preferences get() = preferences("history_notices")

    val settings: Preferences get() = preferences("settings")

    val collectionState: Preferences get() = FilePreferences(File(noBackup, "collected-takes.xml"))

    val clipboard: Clipboard = copyTarget(system)

    val recordingsRoot: File get() = recordingsFolder(files, noBackup)

    val earlierRecordingsRoot: File? get() = earlierRecordingsFolder(files)

    val collectsWithoutOptIn: Boolean get() = COLLECTS_WITHOUT_OPT_IN

    val labFolder: File get() = File(files, "lab")

    companion object {
        fun forApp(context: Context) = context.applicationContext.let { app ->
            Storage(app.filesDir, app.noBackupFilesDir,
                { name -> AndroidPreferences(app.getSharedPreferences(name, Context.MODE_PRIVATE)) },
                { app.getExternalFilesDir(null) },
                { text -> (app.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
                    .setPrimaryClip(ClipData.newPlainText("Transcript", text)) })
        }

        fun under(base: File, external: () -> File? = { File(base, "external") }) = Storage(File(base, "files"),
            File(base, "no_backup"),
            { name -> FilePreferences(File(base, "shared_prefs/$name.xml")) },
            external,
            { text -> runCatching { base.mkdirs(); File(base, "clipboard").writeText(text) } })
    }
}

private class AndroidPreferences(private val prefs: SharedPreferences) : Preferences {
    override fun flag(key: String) = prefs.getBoolean(key, false)
    override fun setFlag(key: String, on: Boolean) = prefs.edit().putBoolean(key, on).apply()
    override fun names(key: String): Set<String> = prefs.getStringSet(key, emptySet())?.toSet() ?: emptySet()
    override fun setNames(key: String, names: Set<String>) { prefs.edit().putStringSet(key, names).commit() }
    override fun number(key: String) = prefs.getInt(key, 0)
    override fun setNumber(key: String, value: Int) = prefs.edit().putInt(key, value).commit()
}

private class FilePreferences(private val file: File) : Preferences {
    private fun read(): Properties? =
        runCatching { Properties().apply { if (file.exists()) file.inputStream().use(::loadFromXML) } }.getOrNull()
    override val readable: Boolean get() = read() != null
    override fun discardUnreadable() = synchronized(lock) { readable || file.deleteRecursively() }
    private fun write(key: String, value: String): Boolean = synchronized(lock) {
        val all = read() ?: return false
        runCatching {
            all.setProperty(key, value)
            file.parentFile?.mkdirs()
            val part = File("${file.path}.part")
            FileOutputStream(part).use { all.storeToXML(it, null); it.fd.sync() }
            Files.move(part.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE)
        }.isSuccess
    }
    override fun flag(key: String) = read()?.getProperty(key) == "true"
    override fun setFlag(key: String, on: Boolean) { write(key, on.toString()) }
    override fun names(key: String) = read()?.getProperty(key).orEmpty().split('\n').filterTo(linkedSetOf()) { it.isNotEmpty() }
    override fun setNames(key: String, names: Set<String>) { write(key, names.joinToString("\n")) }
    override fun number(key: String) = read()?.getProperty(key)?.toIntOrNull() ?: 0
    override fun setNumber(key: String, value: Int) = write(key, value.toString())
    private companion object { val lock = Any() }
}
