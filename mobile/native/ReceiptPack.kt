package org.fireflyfinancialai.receipt_scanner

import java.io.File
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Same format as desktop receipt_bundle.py. Only JPEG bytes, in capture order. */
object ReceiptPack {
    fun write(inputs: List<File>, output: File) {
        require(inputs.size in 1..6 && inputs.distinct().size == inputs.size) { "Select one to six distinct photos" }
        require(inputs.all { it.length() in 2L..20L*1024*1024 } && inputs.sumOf { it.length() } <= 60L*1024*1024) { "Photos exceed the receipt bundle limit" }
        inputs.forEach { f -> f.inputStream().use { require(it.read()==0xff && it.read()==0xd8) { "Capture is not JPEG" } } }
        try {
            ZipOutputStream(output.outputStream().buffered()).use { z ->
                inputs.forEachIndexed { i,f ->
                    val entry=ZipEntry("frame-%02d.jpg".format(Locale.ROOT,i+1)); entry.time=0L
                    z.putNextEntry(entry); f.inputStream().use { it.copyTo(z) }; z.closeEntry()
                }
            }
            require(output.length()<=64L*1024*1024) { "Receipt bundle too large" }
        } catch(e:Exception) { output.delete(); throw e }
    }
}
