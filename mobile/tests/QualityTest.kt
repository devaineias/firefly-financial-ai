package org.fireflyfinancialai.receipt_scanner

private const val W = 480
private const val H = 640
private fun sample(base: Int = 235, ink: Int = 30): ByteArray = ByteArray(W*H) { i ->
    val x = i%W; val y = i/W
    val line = y%24 in 5..14 && x in 40..430
    val glyph = x%15 in 1..3 || (y%24 in 5..6 && x%15 in 1..9) || (y%24 in 11..12 && x%15 in 1..9)
    (if (line && glyph) ink else base).toByte()
}
private fun blur(src: ByteArray, radius: Int): ByteArray = ByteArray(src.size) { i ->
    val x=i%W; val y=i/W; var sum=0; var count=0
    for (dy in -radius..radius) for (dx in -radius..radius) {
        sum += src[(y+dy).coerceIn(0,H-1)*W+(x+dx).coerceIn(0,W-1)].toInt() and 255; count++
    }
    (sum/count).toByte()
}
fun main() {
    val sharp=Quality.inspect(sample(),W,H)
    val blurred=Quality.inspect(blur(sample(),4),W,H)
    val dark=Quality.inspect(sample(105,20),W,H)
    val blank=Quality.inspect(ByteArray(W*H){240.toByte()},W,H)
    val uneven=Quality.inspect(sample().mapIndexed { i,b -> if (i%W < W/2) ((b.toInt() and 255)/3).toByte() else b }.toByteArray(),W,H)
    println("sharp: $sharp\nblurred: $blurred\ndark: $dark\nblank: $blank\nuneven: $uneven")
    check(sharp.issues.isEmpty()) { "Sharp synthetic receipt rejected" }
    check(blurred.issues.isNotEmpty() && blurred.sharpness < sharp.sharpness)
    check(dark.issues.any { it.contains("Too dark") })
    check(blank.issues.any { it.contains("Little visible text") })
    check(uneven.issues.any { it.contains("Uneven lighting") })
    check(runCatching { Quality.inspect(ByteArray(5), W, H) }.isFailure)
    println("6 quality checks passed")
}
