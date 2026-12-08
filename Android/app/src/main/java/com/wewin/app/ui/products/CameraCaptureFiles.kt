package com.wewin.app.ui.products

import java.io.File
import java.io.IOException

internal class CameraCaptureFiles(private val directory: File) {
    fun create(): File {
        if (!directory.isDirectory && !directory.mkdirs()) throw IOException("Cannot create camera directory")
        return File.createTempFile("capture-", ".jpg", directory)
    }

    fun owned(path: String?): File? {
        if (path == null) return null
        val file = File(path)
        return runCatching { file.takeIf {
            it.name.startsWith("capture-") && it.extension == "jpg" &&
                it.canonicalFile.parentFile == directory.canonicalFile
        } }.getOrNull()
    }

    fun valid(path: String?): File? = owned(path)?.takeIf { it.isFile && it.length() in 1..MAX_BYTES }

    fun delete(path: String?) { owned(path)?.delete() }

    fun prune(excluded: Set<String>, now: Long = System.currentTimeMillis()) {
        directory.listFiles()?.forEach { file ->
            if (file.path !in excluded && now - file.lastModified() > 24 * 60 * 60 * 1000L) delete(file.path)
        }
    }

    companion object { const val MAX_BYTES = 100L * 1024 * 1024 }
}
