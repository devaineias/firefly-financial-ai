package org.fireflyfinancialai.receipt_scanner

import android.graphics.*
import android.media.ExifInterface
import java.io.File
import java.util.UUID
import kotlin.math.*

object ReceiptImages {
    const val MAX_PIXELS = 16_000_000L
    const val MAX_HEIGHT = 14000
    private fun temp(dir:File,extension:String="jpg")=File(dir,"scan-${UUID.randomUUID()}.$extension")
    private fun bounds(f:File):Pair<Int,Int> {
        val o=BitmapFactory.Options().apply{inJustDecodeBounds=true};BitmapFactory.decodeFile(f.path,o)
        require(o.outWidth>0&&o.outHeight>0&&o.outWidth.toLong()*o.outHeight<=100_000_000L){"Invalid or oversized photo"}
        return o.outWidth to o.outHeight
    }
    private fun oriented(f:File):Bitmap {
        val (w,h)=bounds(f);var sample=1
        val maxSource=min(12_000_000L,Runtime.getRuntime().maxMemory()/20)
        while(w.toLong()*h/sample/sample>maxSource)sample*=2
        val src=BitmapFactory.decodeFile(f.path,BitmapFactory.Options().apply{inSampleSize=sample;inPreferredConfig=Bitmap.Config.ARGB_8888})?:error("Cannot decode photo")
        val orientation=runCatching{ExifInterface(f.path).getAttributeInt(ExifInterface.TAG_ORIENTATION,1)}.getOrDefault(1)
        val matrix=Matrix()
        when(orientation){2->matrix.setScale(-1f,1f);3->matrix.setRotate(180f);4->matrix.setScale(1f,-1f);5->{matrix.setRotate(90f);matrix.postScale(-1f,1f)};6->matrix.setRotate(90f);7->{matrix.setRotate(270f);matrix.postScale(-1f,1f)};8->matrix.setRotate(270f)}
        if(matrix.isIdentity)return src
        return try{Bitmap.createBitmap(src,0,0,src.width,src.height,matrix,true).also{if(it!==src)src.recycle()}}catch(e:Exception){src.recycle();throw e}
    }
    private fun gray(b:Bitmap,w:Int,h:Int):Geometry.Gray {
        val small=Bitmap.createScaledBitmap(b,w,h,true)
        try{val p=IntArray(w*h);small.getPixels(p,0,w,0,0,w,h);return Geometry.Gray(w,h,ByteArray(p.size){i-> val c=p[i];((77*(c shr 16 and 255)+150*(c shr 8 and 255)+29*(c and 255)) shr 8).toByte()})}finally{if(small!==b)small.recycle()}
    }
    private fun jpeg(b:Bitmap,dir:File,quality:Int):File {
        val out=temp(dir);try{out.outputStream().use{require(b.compress(Bitmap.CompressFormat.JPEG,quality,it)){"JPEG encoding failed"}};require(out.length()<=20L*1024*1024){"Image exceeds receipt sorter size limit"};return out}catch(e:Exception){out.delete();throw e}
    }
    private fun intermediate(b:Bitmap,dir:File):File {
        val out=temp(dir,"png")
        try {
            // Avoid repeatedly recompressing previously accepted receipt lines.
            require((dir.listFiles()?.filter{it.name.startsWith("scan-")}?.sumOf{it.length()} ?: 0L) < 384L*1024*1024) { "Scan cache is full; review or discard your scan" }
            out.outputStream().use{require(b.compress(Bitmap.CompressFormat.PNG,100,it)){"Intermediate encoding failed"}}
            require(out.length()<=64L*1024*1024){"Intermediate scan too large"};return out
        }catch(e:Exception){out.delete();throw e}
    }
    fun finalise(file:File,dir:File,width:Int):File {
        if(file.extension.lowercase() in listOf("jpg","jpeg"))return file
        val (w,h)=bounds(file)
        require(w.toLong()*h<=MAX_PIXELS&&h<=MAX_HEIGHT){"Scan exceeds image limit"}
        require(w.toLong()*h*8<=Runtime.getRuntime().maxMemory()){ "Scan too large to encode safely" }
        val b=BitmapFactory.decodeFile(file.path)?:error("Cannot decode scan")
        try{return jpeg(b,dir,if(width==1800)97 else 95)}finally{b.recycle()}
    }
    fun prepare(file:File,dir:File,width:Int,section:Boolean):Map<String,Any> {
        require(width==1200||width==1800)
        val b=oriented(file)
        try{
            val scale=min(1.0,720.0/max(b.width,b.height));val sw=max(16,(b.width*scale).roundToInt());val sh=max(16,(b.height*scale).roundToInt())
            val q=Geometry.paper(gray(b,sw,sh),section)
            if(q==null)return mapOf("path" to file.path,"cropped" to false,"warning" to "Paper edges uncertain. Use a dark plain surface; keep both side edges visible.")
            fun x(p: Geometry.Point) = (p.x * b.width / sw).toFloat()
            fun y(p: Geometry.Point) = (p.y * b.height / sh).toFloat()
            val p=listOf(q.tl,q.tr,q.br,q.bl);val src=FloatArray(8){i->if(i%2==0)x(p[i/2]) else y(p[i/2])}
            fun dist(a:Int,c:Int)=hypot((src[2*a]-src[2*c]).toDouble(),(src[2*a+1]-src[2*c+1]).toDouble())
            val nativeW=(dist(0,1)+dist(2,3))/2;val nativeH=(dist(0,3)+dist(1,2))/2
            val factor=minOf(1.0,width/nativeW,MAX_HEIGHT/nativeH,sqrt(MAX_PIXELS/(nativeW*nativeH)))
            val w=max(32,(nativeW*factor).roundToInt());val h=max(32,(nativeH*factor).roundToInt())
            if(section && w<width*.70)return mapOf("path" to file.path,"cropped" to false,"warning" to "Too little source detail. Move closer while keeping both edges visible.")
            val matrix=Matrix();require(matrix.setPolyToPoly(src,0,floatArrayOf(0f,0f,w.toFloat(),0f,w.toFloat(),h.toFloat(),0f,h.toFloat()),0,4)){"Perspective correction failed"}
            val out=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888)
            try{Canvas(out).apply{drawColor(Color.WHITE);drawBitmap(b,matrix,Paint(Paint.FILTER_BITMAP_FLAG))};val result=if(section)intermediate(out,dir) else jpeg(out,dir,if(width==1800)97 else 95);return mapOf("path" to result.path,"cropped" to true,"width" to w,"height" to h)}finally{out.recycle()}
        }finally{b.recycle()}
    }
    fun inspect(file:File):Map<String,Any> {
        val (w,h)=bounds(file)
        // Rectified scans are upright. For original camera captures honor EXIF.
        val orientation=runCatching{ExifInterface(file.path).getAttributeInt(ExifInterface.TAG_ORIENTATION,1)}.getOrDefault(1)
        val results=mutableListOf<Quality.Result>()
        if(h>2*w && orientation==1){
            @Suppress("DEPRECATION") val decoder=BitmapRegionDecoder.newInstance(file.path,false)?:error("Cannot decode tall scan")
            try {
                val count=ceil(h.toDouble()/(w*1.35)).toInt().coerceIn(1,20)
                for(i in 0 until count){
                    val top=i*h/count;val bottom=(i+1)*h/count
                    var sample=1;while(max(w,bottom-top)/sample>1600)sample*=2
                    val b=decoder.decodeRegion(Rect(0,top,w,bottom),BitmapFactory.Options().apply{inSampleSize=sample})?:error("Cannot read section")
                    try{results+=qualityBitmap(b)}finally{b.recycle()}
                }
            }finally{decoder.recycle()}
        }else{
            val b=oriented(file);try{results+=qualityBitmap(b)}finally{b.recycle()}
        }
        val worst=results.minByOrNull{it.sharpness}?:error("No quality result")
        val warnings=results.flatMapIndexed{i,r->r.issues.map{if(results.size>1)"Section ${i+1}: $it" else it}}.distinct()
        return worst.map()+mapOf("issues" to warnings,"width" to (if(orientation in 5..8)h else w),"height" to (if(orientation in 5..8)w else h),"sectionsChecked" to results.size)
    }
    private fun qualityBitmap(b:Bitmap):Quality.Result {
        val scale=min(1.0,960.0/max(b.width,b.height));val w=max(32,(b.width*scale).roundToInt());val h=max(32,(b.height*scale).roundToInt())
        val g=gray(b,w,h);return Quality.inspect(g.data,w,h)
    }
    private fun manualTail(ah:Int,aw:Int,bh:Int,bw:Int)=min(ah,(bh.toDouble()*aw/bw*1.35).roundToInt())
    fun manualPreview(previous:File,next:File,dir:File):Map<String,Any> {
        val (aw,ah)=bounds(previous);val (bw,bh)=bounds(next)
        val tailH=manualTail(ah,aw,bh,bw)
        @Suppress("DEPRECATION") val decoder=BitmapRegionDecoder.newInstance(previous.path,false)?:error("Cannot open previous scan")
        try {
            var sample=1
            while(max(aw,tailH)/sample>1800)sample*=2
            val b=decoder.decodeRegion(Rect(0,ah-tailH,aw,ah),BitmapFactory.Options().apply{inSampleSize=sample})?:error("Cannot read previous section")
            try {
                val f=jpeg(b,dir,96)
                return mapOf("path" to f.path,"width" to aw,"height" to tailH,"nextWidth" to bw,"nextHeight" to bh)
            }finally{b.recycle()}
        }finally{decoder.recycle()}
    }
    fun manualJoin(previous:File,next:File,dir:File,previousFraction:Double,nextFraction:Double):File {
        val (aw,ah)=bounds(previous);val (bw,bh)=bounds(next)
        require(abs(aw-bw).toDouble()/max(aw,bw)<=.12){"Section width changed too much; retake at the same distance"}
        val cut=Geometry.manualCut(aw,ah,bw,bh,manualTail(ah,aw,bh,bw),previousFraction,nextFraction)
        require(cut.height<=MAX_HEIGHT&&aw.toLong()*cut.height<=MAX_PIXELS){"Scan reached safe image limit"}
        require(aw.toLong()*ah+bw.toLong()*bh+aw.toLong()*cut.height<=Runtime.getRuntime().maxMemory()/10){"Scan exceeds safe device memory"}
        val a=BitmapFactory.decodeFile(previous.path)?:error("Cannot decode existing scan")
        var b:Bitmap?=null;var output:Bitmap?=null
        try {
            b=BitmapFactory.decodeFile(next.path)?:error("Cannot decode section")
            output=Bitmap.createBitmap(aw,cut.height,Bitmap.Config.ARGB_8888)
            val canvas=Canvas(output);val paint=Paint(Paint.FILTER_BITMAP_FLAG)
            canvas.drawBitmap(a,Rect(0,0,aw,cut.oldCut),Rect(0,0,aw,cut.oldCut),paint)
            canvas.drawBitmap(b,Rect(0,cut.newCut,bw,bh),Rect(0,cut.oldCut,aw,cut.height),paint)
            return intermediate(output,dir)
        }finally{output?.recycle();b?.recycle();a.recycle()}
    }
    /** Merge rectified images. No stitching if the overlap is ambiguous. */
    fun join(previous:File,next:File,dir:File):Map<String,Any> {
        val (aw,ah)=bounds(previous);val (bw,bh)=bounds(next)
        require(abs(aw-bw).toDouble()/max(aw,bw)<=.12){"Section scale changed too much; keep the camera at the same distance"}
        val w=aw;val nh=(bh.toDouble()*w/bw).roundToInt();val tailH=min(ah,(nh*1.10).roundToInt())
        require(aw.toLong()*ah+ bw.toLong()*bh + w.toLong()*(ah+ceil(nh*1.08).toLong()+tailH) <= Runtime.getRuntime().maxMemory()/10){"Scan exceeds safe device memory; use Standard profile or a shorter scan"}
        val a=BitmapFactory.decodeFile(previous.path)?:error("Cannot decode existing scan")
        var b:Bitmap?=null;var tail:Bitmap?=null;var output:Bitmap?=null
        try{
            b=BitmapFactory.decodeFile(next.path)?:error("Cannot decode section")
            tail=Bitmap.createBitmap(a,0,ah-tailH,aw,tailH)
            val sw=96;val ga=gray(tail,sw,max(16,(tailH.toDouble()*sw/w).roundToInt()));val gb=gray(b,sw,max(16,(nh.toDouble()*sw/w).roundToInt()))
            var why="Unknown match failure"
            val match=Geometry.overlap(ga,gb,diagnostic={why=it})?:error("Overlap rejected: $why. Retake with roughly half of the previous section visible.")
            val fineW=256
            val fa=gray(tail,fineW,max(16,(tailH.toDouble()*fineW/w).roundToInt()));val fb=gray(b,fineW,max(16,(nh.toDouble()*fineW/w).roundToInt()))
            val fine=Geometry.overlap(fa,fb,(match.overlap.toDouble()*fa.h/ga.h).roundToInt(),diagnostic={why=it},expectedScale=match.scale)?:error("Overlap refinement rejected: $why. Hold the phone parallel and retake.")
            val correctedHeight=(fine.scale*fb.h*tailH/fa.h).roundToInt()
            val overlap=(fine.overlap.toDouble()*tailH/fa.h).roundToInt()
            require(overlap in 1 until min(ah,correctedHeight)){"Invalid overlap geometry; retake section"}
            val h=ah+correctedHeight-overlap
            require(h<=MAX_HEIGHT&&w.toLong()*h<=MAX_PIXELS){"Scan reached safe image limit. Use Standard profile or a shorter scan."}
            output=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888)
            val canvas=Canvas(output)
            // Prefer a blank horizontal seam visible in both sections. Require a small
            // vertical margin, so residual sub-pixel registration cannot cut a glyph.
            fun rowInk(g:Geometry.Gray,y:Int):Double {
                val xs=(g.w/12 until g.w*11/12).map{g[it,y]}.sorted();val white=xs[(xs.size*.85).toInt()]
                return xs.count{it<white-35}.toDouble()/xs.size
            }
            fun seamInk(y:Int):Double = (-2..2).maxOf { dy -> max(rowInk(fa,fa.h-fine.overlap+y+dy),rowInk(fb,((y+dy)/fine.scale).roundToInt().coerceIn(0,fb.h-1))) }
            val candidates=(max(3,(fine.overlap*.25).toInt())..min(fine.overlap-4,(fine.overlap*.75).toInt()))
            val seam=candidates.minByOrNull{seamInk(it)+abs(it-fine.overlap/2.0)*.0001}?:error("Overlap too short for a safe seam")
            require(seamInk(seam)<.035){"No clear line break in overlap. Retake with more overlap."}
            val fromNext=(seam.toDouble()*tailH/fa.h).roundToInt().coerceIn(1,overlap-1)
            val cut=ah-overlap+fromNext;val startB=(fromNext.toDouble()*bh/correctedHeight).roundToInt().coerceIn(0,bh-1)
            val paint=Paint(Paint.FILTER_BITMAP_FLAG)
            canvas.drawBitmap(a,Rect(0,0,aw,cut),Rect(0,0,w,cut),paint)
            canvas.drawBitmap(b,Rect(0,startB,bw,bh),Rect(0,cut,w,h),paint)
            val out=intermediate(output,dir)
            return mapOf("path" to out.path,"overlap" to overlap,"score" to fine.score,"verticalScale" to fine.scale,"width" to w,"height" to h)
        }finally{output?.recycle();if(tail!==a)tail?.recycle();b?.recycle();a.recycle()}
    }
}
