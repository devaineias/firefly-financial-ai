package org.fireflyfinancialai.receipt_scanner
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipFile

fun main() {
    val dir=Files.createTempDirectory("receipt-pack-test").toFile()
    try {
        val a=File(dir,"a.jpg").apply{writeBytes(byteArrayOf(0xff.toByte(),0xd8.toByte(),1,2))}
        val b=File(dir,"b.jpg").apply{writeBytes(byteArrayOf(0xff.toByte(),0xd8.toByte(),3,4))}
        val out=File(dir,"test.receiptpack")
        ReceiptPack.write(listOf(a,b),out)
        ZipFile(out).use { z ->
            check(z.entries().toList().map{it.name}==listOf("frame-01.jpg","frame-02.jpg"))
            check(z.getInputStream(z.getEntry("frame-01.jpg")).readBytes().contentEquals(a.readBytes()))
            check(z.getInputStream(z.getEntry("frame-02.jpg")).readBytes().contentEquals(b.readBytes()))
        }
        val original=out.readBytes();ReceiptPack.write(listOf(a,b),out);check(original.contentEquals(out.readBytes()))
        check(runCatching{ReceiptPack.write(emptyList(),out)}.isFailure)
        check(runCatching{ReceiptPack.write(listOf(a,a),out)}.isFailure)
        val bad=File(dir,"bad.jpg").apply{writeText("not jpeg")};check(runCatching{ReceiptPack.write(listOf(bad),out)}.isFailure)
        println("6 receipt pack checks passed (order, two byte checks, stable output, invalid count/duplicate/format rejection)")
    } finally {dir.deleteRecursively()}
}
