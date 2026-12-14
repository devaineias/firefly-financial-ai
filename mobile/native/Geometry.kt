package org.fireflyfinancialai.receipt_scanner

import kotlin.math.*

/** Conservative paper detection and vertical registration; no Android dependencies. */
object Geometry {
    data class Gray(val w: Int, val h: Int, val data: ByteArray) {
        init { require(w >= 16 && h >= 16 && data.size == w*h) }
        operator fun get(x: Int, y: Int) = data[y*w+x].toInt() and 255
    }
    data class Point(val x: Double, val y: Double)
    data class Quad(val tl: Point, val tr: Point, val br: Point, val bl: Point)
    private fun median(a: List<Double>) = a.sorted()[a.size/2]
    private fun fit(points: List<Point>): Pair<Double, Double> {
        val my = points.map { it.y }.average(); val mx = points.map { it.x }.average()
        val slope = points.sumOf { (it.y-my)*(it.x-mx) } / points.sumOf { (it.y-my).pow(2) }.coerceAtLeast(1.0)
        return slope to (mx-slope*my)
    }
    /** Light paper on a contrasting darker background. Section mode permits top/bottom clipping. */
    fun paper(g: Gray, section: Boolean): Quad? {
        val w=g.w; val h=g.h
        val sides=mutableListOf<Double>(); val center=mutableListOf<Double>()
        for (y in h/5 until h*4/5 step 3) {
            sides += g[w/25,y].toDouble(); sides += g[w-1-w/25,y].toDouble()
            for(x in w*2/5 until w*3/5 step 4) center += g[x,y].toDouble()
        }
        val bg=median(sides); val light=center.sorted()[(center.size*.8).toInt()]
        if(light-bg<40 || light<125) return null
        val threshold=(bg+(light-bg)*.52).toInt()
        val left=mutableListOf<Point>(); val right=mutableListOf<Point>()
        // Smooth over narrow printed strokes; require both paper edges within the frame.
        for(y in 1 until h-1) {
            fun bright(x:Int):Boolean { var n=0; for(dx in -2..2) if(g[(x+dx).coerceIn(0,w-1),y]>=threshold) n++; return n>=4 }
            var a=1; while(a<w-2 && !bright(a)) a++
            var b=w-2; while(b>a && !bright(b)) b--
            if(a<w*.025 || b>w*.975 || b-a<w*.25 || a>w*.48 || b<w*.52) continue
            var inside=0; var count=0
            for(x in a..b step 3){if(g[x,y]>=threshold)inside++;count++}
            if(inside.toDouble()/count<.58)continue
            left+=Point(a.toDouble(),y.toDouble());right+=Point(b.toDouble(),y.toDouble())
        }
        if(left.size<h*.40)return null
        val top=left.first().y; val bottom=left.last().y
        if(bottom-top<h*.45 || left.size<(bottom-top)*.72)return null
        if(!section && (top<h*.025 || bottom>h*.975))return null
        // Robust side-line fit, excluding ragged top/bottom and isolated printing noise.
        val middle=left.indices.filter { left[it].y>top+(bottom-top)*.08 && left[it].y<bottom-(bottom-top)*.08 }
        if(middle.size<12)return null
        fun robust(points:List<Point>):Pair<Double,Double>? {
            val p=middle.map{points[it]}; val f=fit(p)
            val inliers=p.filter{abs(it.x-(f.first*it.y+f.second))<w*.045}
            if(inliers.size<p.size*.85)return null
            return fit(inliers)
        }
        val l=robust(left)?:return null;val r=robust(right)?:return null
        val pad=max(2.0,w*.008)
        val t=(top-pad).coerceAtLeast(0.0);val b=(bottom+pad).coerceAtMost(h-1.0)
        val q=Quad(Point(l.first*t+l.second-pad,t),Point(r.first*t+r.second+pad,t),Point(r.first*b+r.second+pad,b),Point(l.first*b+l.second-pad,b))
        if(listOf(q.tl,q.tr,q.br,q.bl).any{it.x<0||it.x>w-1})return null
        val tw=q.tr.x-q.tl.x;val bw=q.br.x-q.bl.x
        if(min(tw,bw)<w*.23 || max(tw,bw)/min(tw,bw)>1.65)return null
        // Top/bottom are horizontal estimates, not arbitrary 4-corner document recognition.
        // Reject noticeably tilted horizontal boundaries in quick mode.
        if(!section){
            fun firstBright(x:Int):Int=(0 until h).firstOrNull{g[x,it]>=threshold && (it+3 until min(h,it+9)).count{yy->g[x,yy]>=threshold}>=3}?:h
            fun lastBright(x:Int):Int=(h-1 downTo 0).firstOrNull{g[x,it]>=threshold && (max(0,it-8) until max(0,it-2)).count{yy->g[x,yy]>=threshold}>=3}?:-1
            val xs=listOf(.28,.50,.72).map{(q.tl.x+tw*it).roundToInt().coerceIn(0,w-1)}
            val ts=xs.map(::firstBright);val bs=xs.map(::lastBright)
            if(ts.max()-ts.min()>h*.045||bs.max()-bs.min()>h*.045)return null
        }
        return q
    }

    /** Sample the paper interior, excluding the background and narrow margins. */
    fun interior(g:Gray,q:Quad):Gray {
        val h=((q.bl.y-q.tl.y)*.92).roundToInt().coerceAtLeast(32)
        val w=(((q.tr.x-q.tl.x+q.br.x-q.bl.x)/2)*.92).roundToInt().coerceAtLeast(32)
        val data=ByteArray(w*h){i->
            val u=.04+.92*(i%w).toDouble()/(w-1);val v=.04+.92*(i/w).toDouble()/(h-1)
            val lx=q.tl.x+(q.bl.x-q.tl.x)*v;val rx=q.tr.x+(q.br.x-q.tr.x)*v
            val x=(lx+(rx-lx)*u).roundToInt().coerceIn(0,g.w-1);val y=(q.tl.y+(q.bl.y-q.tl.y)*v).roundToInt().coerceIn(0,g.h-1)
            g[x,y].toByte()
        }
        return Gray(w,h,data)
    }
    fun portrait(g:Gray):Gray = if(g.w<=g.h)g else Gray(g.h,g.w,ByteArray(g.w*g.h){i->g[i/g.h,g.h-1-i%g.h].toByte()})

    data class ManualCut(val oldCut:Int,val newCut:Int,val height:Int)
    /** Pixel coordinates derived from explicitly selected corresponding gaps. */
    fun manualCut(aw:Int,ah:Int,bw:Int,bh:Int,tailH:Int,previousFraction:Double,nextFraction:Double):ManualCut {
        require(aw>0&&ah>0&&bw>0&&bh>0&&tailH in 1..ah){"Invalid scan geometry"}
        require(previousFraction in .02.. .98 && nextFraction in .02.. .98){"Select a gap inside both images"}
        val oldCut=ah-tailH+(tailH*previousFraction).roundToInt()
        val newCut=(bh*nextFraction).roundToInt()
        val scale=aw.toDouble()/bw
        val remaining=((bh-newCut)*scale).roundToInt()
        val height=oldCut+remaining
        require(oldCut in 1 until ah && newCut in 1 until bh){"Select an interior line gap"}
        require(oldCut-(newCut*scale).roundToInt()>=0){"Selected lines would place the new section before the scan start"}
        require(height-ah>=max(16,(bh*scale*.04).roundToInt())){"Not enough new content; move down farther or check the selected gaps"}
        return ManualCut(oldCut,newCut,height)
    }

    data class Match(val overlap: Int,val score: Double,val margin: Double,val scale: Double=1.0)
    /** Match bottom of A to top of B, allowing modest residual vertical scale
     * differences after width normalization. Scale is A rows per B row.
     * Blank/repetitive content and near-identical frames still cannot be joined.
     */
    fun overlap(a:Gray,b:Gray, expected:Int?=null, diagnostic:((String)->Unit)?=null,
                expectedScale:Double?=null):Match? {
        require(a.w==b.w)
        val w=a.w; val minH=min(a.h,b.h)
        val lo=max(max(24,(minH*.20).roundToInt()),expected?.minus(18)?:0)
        val hi=min(a.h,expected?.plus(18)?:ceil(b.h*1.06).toInt())
        if(hi<=lo){diagnostic?.invoke("No valid overlap search range ($lo..$hi samples)");return null}
        val x0=w/8; val x1=w*7/8; val bins=16
        fun features(g:Gray):Array<DoubleArray> {
            val raw=Array(g.h){y->
                val vals=(x0 until x1).map{g[it,y]}.sorted(); val white=vals[(vals.size*.85).toInt()]
                DoubleArray(bins){k->
                    val s=x0+(x1-x0)*k/bins;val e=x0+(x1-x0)*(k+1)/bins
                    (s until e).sumOf{max(0,white-g[it,y]-12).toDouble()}/max(1,e-s)
                }
            }
            // A little horizontal smoothing tolerates residual sub-bin displacement.
            return Array(g.h){y->DoubleArray(bins){k->
                .70*raw[y][k]+.15*raw[y][max(0,k-1)]+.15*raw[y][min(bins-1,k+1)]
            }}
        }
        val af=features(a);val bf=features(b)
        fun score(n:Int,scale:Double):Double {
            if(n>floor(b.h*scale).toInt())return -1.0
            var aa=0.0;var bb=0.0;var ab=0.0;var active=0
            for(y in 2 until n-2){
                val p=af[a.h-n+y];val yy=y/scale;val j=yy.toInt();val t=yy-j
                if(j+1>=b.h)return -1.0
                for(k in 0 until bins){
                    val q=bf[j][k]*(1-t)+bf[j+1][k]*t
                    aa+=p[k]*p[k];bb+=q*q;ab+=p[k]*q;if(p[k]>8&&q>8)active++
                }
            }
            if(active<max(20,n*bins/40)||aa<1||bb<1)return -1.0
            return ab/sqrt(aa*bb)
        }
        // Coarse scale search, followed by local refinement at full sampling width.
        val scales=if(expectedScale==null) (-6..6).map{1.0+it*.01}
            else (-8..8).map{expectedScale+it*.0025}.filter{it in .94..1.06}
        data class Candidate(val n:Int,val scale:Double,val score:Double)
        val scored=(lo..hi).flatMap{n->scales.map{scale->Candidate(n,scale,score(n,scale))}}
            .sortedByDescending{it.score}
        val best=scored.firstOrNull()?:return null
        val rival=scored.firstOrNull{abs(it.n-best.n)>5}?.score?:-1.0
        val fraction=best.n/min(a.h.toDouble(),b.h*best.scale)
        val progress=b.h*best.scale-best.n
        val reason=when {
            best.score<0 -> "Not enough shared text detail"
            best.score<.78 -> "Weak overlap match"
            best.score-rival<.07 -> "Ambiguous or repetitive overlap"
            fraction>.90 || progress<b.h*best.scale*.10 -> "Too little new receipt content; move down farther"
            else -> null
        }
        if(reason!=null){
            diagnostic?.invoke("$reason (score=${(best.score*100).roundToInt()}, margin=${((best.score-rival)*100).roundToInt()}, overlap=${(fraction*100).roundToInt()}%, scale=${(best.scale*1000).roundToInt()/10.0}%)")
            return null
        }
        return Match(best.n,best.score,best.score-rival,best.scale)
    }
}
