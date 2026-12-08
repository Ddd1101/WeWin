package com.wewin.app.ui.products

import java.io.File
import java.io.RandomAccessFile
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class CameraCaptureFilesTest {
    @TempDir lateinit var root: Path
    private fun manager() = CameraCaptureFiles(root.resolve("product-camera").toFile())

    @Test fun createUsesUniqueOwnedJpegFiles() {
        val files = manager()
        val first = files.create()
        val second = files.create()
        assertNotEquals(first.path, second.path)
        assertEquals(root.resolve("product-camera").toFile().canonicalFile, first.canonicalFile.parentFile)
        assertEquals("jpg", first.extension)
        assertEquals(first, files.owned(first.path))
    }

    @Test fun emptyCaptureIsNotAccepted() {
        val files = manager()
        val photo = files.create()
        assertNull(files.valid(photo.path))
        photo.writeBytes(byteArrayOf(1, 2, 3))
        assertEquals(photo, files.valid(photo.path))
    }

    @Test fun maximumSizeBoundaryIsEnforced() {
        val files = manager()
        val photo = files.create()
        RandomAccessFile(photo, "rw").use { it.setLength(100L * 1024 * 1024) }
        assertEquals(photo, files.valid(photo.path))
        RandomAccessFile(photo, "rw").use { it.setLength(100L * 1024 * 1024 + 1) }
        assertNull(files.valid(photo.path))
    }

    @Test fun cancellationDeletesOnlyPendingCapture() {
        val files = manager()
        val selected = files.create().apply { writeBytes(byteArrayOf(1)) }
        val pending = files.create()
        files.delete(pending.path)
        assertFalse(pending.exists())
        assertTrue(selected.exists())
    }

    @Test fun cleanupDoesNotDeleteOutsideOrUnrelatedFiles() {
        val files = manager()
        val outside = root.resolve("capture-outside.jpg").toFile().apply { writeBytes(byteArrayOf(1)) }
        val unrelated = root.resolve("product-camera/other.jpg").toFile().apply { parentFile.mkdirs(); writeBytes(byteArrayOf(1)) }
        files.delete(outside.path)
        files.delete(unrelated.path)
        assertTrue(outside.exists())
        assertTrue(unrelated.exists())
        assertNull(files.owned(outside.path))
        assertNull(files.owned(null))
    }

    @Test fun restoredCaptureCanBeRecognizedByNewManager() {
        val photo = manager().create().apply { writeBytes(byteArrayOf(1)) }
        assertEquals(photo, manager().valid(photo.path))
    }

    @Test fun pruningKeepsActivePhotosAndUnrelatedFiles() {
        val files = manager()
        val stale = files.create()
        val protected = files.create()
        val unrelated = File(protected.parentFile, "other.jpg").apply { writeBytes(byteArrayOf(1)) }
        val now = System.currentTimeMillis()
        for (file in listOf(stale, protected, unrelated)) assertTrue(file.setLastModified(now - 48L * 60 * 60 * 1000))
        files.prune(setOf(protected.path), now)
        assertFalse(stale.exists())
        assertTrue(protected.exists())
        assertTrue(unrelated.exists())
    }
}
