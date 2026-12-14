package org.fireflyfinancialai.receipt_scanner

import kotlin.math.*

/** Heuristic image-quality checks, not OCR or document recognition. */
object Quality {
    data class Result(val brightness: Int, val contrast: Int, val sharpness: Double,
                      val edgePercent: Double, val shadowSpread: Int, val darkPercent: Double,
                      val issues: List<String>) {
        fun map(): Map<String, Any> = mapOf("brightness" to brightness, "contrast" to contrast,
            "sharpness" to sharpness, "edgePercent" to edgePercent, "shadowSpread" to shadowSpread,
            "darkPercent" to darkPercent, "issues" to issues)
    }
    fun inspect(bytes: ByteArray, w: Int, h: Int): Result {
        require(w in 32..1600 && h in 32..1600 && bytes.size == w*h)
        fun at(x: Int, y: Int) = bytes[y*w+x].toInt() and 255
        val hist = IntArray(256)
        bytes.forEach { hist[it.toInt() and 255]++ }
        fun percentile(hist: IntArray, p: Double): Int {
            val target = ceil(hist.sum()*p).toInt().coerceAtLeast(1)
            var count = 0
            for (i in hist.indices) { count += hist[i]; if (count >= target) return i }
            return 255
        }
        val bright = percentile(hist, .80)
        val contrast = percentile(hist, .90) - percentile(hist, .10)
        val dark = hist.take(45).sum()*100.0/bytes.size
        val tileLights = mutableListOf<Int>()
        val tileSharp = mutableListOf<Double>()
        var edgeCount = 0; var count = 0
        for (ty in 0 until 4) for (tx in 0 until 4) {
            val x0 = max(1, tx*w/4); val x1 = min(w-1,(tx+1)*w/4)
            val y0 = max(1, ty*h/4); val y1 = min(h-1,(ty+1)*h/4)
            val local = IntArray(256)
            var gradients = 0.0; var laplacians = 0.0; var edges = 0; var n = 0
            for (y in y0 until y1) for (x in x0 until x1) {
                val c = at(x,y); val l = at(x-1,y); val r = at(x+1,y)
                val u = at(x,y-1); val d = at(x,y+1)
                local[c]++; n++
                val g = max(abs(r-l),abs(d-u))
                if (g >= 24) { edges++; gradients += g; laplacians += abs(l+r+u+d-4*c) }
            }
            tileLights += percentile(local,.85)
            if (edges > max(10,n/150)) tileSharp += laplacians/gradients.coerceAtLeast(1.0)
            edgeCount += edges; count += n
        }
        val sorted = tileSharp.sorted()
        val sharp = if (sorted.isEmpty()) 0.0 else sorted[sorted.size/2]
        val ep = edgeCount*100.0/count.coerceAtLeast(1)
        val lights = tileLights.sorted()
        val shadows = lights[lights.size-2]-lights[1]
        val issues = mutableListOf<String>()
        if (bright < 145) issues += "Too dark — add light or try the torch"
        if (dark > 30 || shadows > 80) issues += "Uneven lighting or dark background — reposition receipt"
        if (contrast < 30 || ep < .45) issues += "Little visible text contrast — move closer or refocus"
        if (ep >= .45 && sharp < .36) issues += "Possible blur — hold still and refocus"
        return Result(bright,contrast,sharp,ep,shadows,dark,issues)
    }
}
