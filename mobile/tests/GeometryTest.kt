package org.fireflyfinancialai.receipt_scanner
import kotlin.math.*
import kotlin.random.Random

private fun synthetic(w:Int=240,h:Int=360,clip:Boolean=false,skew:Boolean=false):Geometry.Gray {
    val bytes=ByteArray(w*h){i->
        val x=i%w;val y=i/w;val l=if(skew) 60-y/20 else 55;val r=if(skew) 180+y/25 else 185
        val paper=x in l..r && (clip||y in 25..335)
        (if(!paper) 40 else if(x in l+12..r-12 && y%22 in 8..12 && x%11 in 2..4) 45 else 236).toByte()
    };return Geometry.Gray(w,h,bytes)
}
private fun page():Geometry.Gray {
    val w=96;val h=360;val a=ByteArray(w*h){235.toByte()};val r=Random(72)
    for(y in 6 until h-8 step 9){val offset=r.nextInt(8,20);val end=r.nextInt(46,85);for(x in offset until end){if(r.nextBoolean())for(d in 0..2)a[(y+d)*w+x]=r.nextInt(20,65).toByte()}}
    return Geometry.Gray(w,h,a)
}
private fun crop(g:Geometry.Gray,y:Int,h:Int,dim:Boolean=false)=Geometry.Gray(g.w,h,g.data.copyOfRange(y*g.w,(y+h)*g.w).map{if(dim)((it.toInt() and 255)*.78+10).roundToInt().toByte() else it}.toByteArray())
fun main(){
    val q=Geometry.paper(synthetic(),false)?:error("paper missing")
    check(abs(q.tl.x-55)<6&&abs(q.br.y-335)<6)
    check(Geometry.paper(synthetic(clip=true),false)==null)
    check(Geometry.paper(synthetic(clip=true),true)!=null)
    val skew=Geometry.paper(synthetic(skew=true),false)?:error("trapezoid missing")
    check(skew.bl.x<skew.tl.x&&skew.br.x>skew.tr.x)
    check(Geometry.paper(Geometry.Gray(240,360,ByteArray(240*360){235.toByte()}),false)==null)
    val p=page();val a=crop(p,0,180);val b=crop(p,100,180,true)
    val match=Geometry.overlap(a,b)?:error("unique overlap missing")
    check(match.overlap==80){"unexpected overlap $match"}
    check(Geometry.overlap(a,crop(p,180,180))==null)
    val seventy=Geometry.overlap(a,crop(p,54,180))?:error("70 percent overlap rejected")
    check(abs(seventy.overlap-126)<=1)
    val eighty=Geometry.overlap(a,crop(p,36,180))?:error("80 percent overlap rejected")
    check(abs(eighty.overlap-144)<=1)
    // Simulate vertical size changes after independent paper rectification.
    val source=crop(p,54,180)
    for (scale in listOf(.96,1.04)) {
        val hh=(source.h/scale).roundToInt()
        val resized=Geometry.Gray(source.w,hh,ByteArray(source.w*hh){i->
            val y=(i/source.w*scale).coerceIn(0.0,source.h-1.0);val j=y.toInt();val t=y-j
            (source[i%source.w,j]*(1-t)+source[i%source.w,min(j+1,source.h-1)]*t).roundToInt().toByte()
        })
        val scaled=Geometry.overlap(a,resized)?:error("Scaled overlap rejected: $scale")
        check(abs(scaled.overlap-126)<=2 && abs(scaled.scale-scale)<=.025){"Incorrect scaled match $scaled"}
        val fine=Geometry.overlap(a,resized,126,expectedScale=scaled.scale)?:error("Scaled refinement rejected")
        check(abs(fine.overlap-126)<=2)
    }
    check(Geometry.overlap(a,a)==null)
    val repeat=Geometry.Gray(96,180,ByteArray(96*180){i->if(i/96%12 in 3..5&&i%96%9 in 2..4)40 else 235.toByte()})
    check(Geometry.overlap(repeat,repeat)==null)
    val blank=Geometry.Gray(96,180,ByteArray(96*180){230.toByte()})
    var failure=""
    check(Geometry.overlap(blank,blank,diagnostic={failure=it})==null)
    check(failure.contains("Not enough shared text detail"))
    failure=""
    check(Geometry.overlap(a,b,expected=10000,diagnostic={failure=it})==null)
    check(failure.contains("No valid overlap search range"))
    val inner=Geometry.interior(synthetic(),q);check(inner.w<synthetic().w && inner.h<synthetic().h && inner[inner.w/2,inner.h/2]>180)
    val portrait=Geometry.portrait(Geometry.Gray(64,32,ByteArray(64*32){i->(i%64).toByte()}));check(portrait.w==32&&portrait.h==64&&portrait[0,63]==63)
    val cut70=Geometry.manualCut(1200,2000,1200,2000,2000,.85,.55)
    check(cut70==Geometry.ManualCut(1700,1100,2600))
    val cut50=Geometry.manualCut(1200,3000,1200,2000,2700,2000.0/2700,.35)
    check(cut50==Geometry.ManualCut(2300,700,3600))
    val rescale=Geometry.manualCut(1200,2000,1000,1500,2000,.75,.30)
    check(rescale==Geometry.ManualCut(1500,450,2760))
    check(runCatching{Geometry.manualCut(1200,2000,1200,2000,2000,.5,.5)}.isFailure)
    check(runCatching{Geometry.manualCut(1200,2000,1200,2000,2000,.1,.9)}.isFailure)
    check(runCatching{Geometry.manualCut(1200,2000,1200,2000,2000,Double.NaN,.3)}.isFailure)
    println("6 manual seam geometry checks passed")
    println("Geometry/registration checks passed, including rejection diagnostics: $match")
}
