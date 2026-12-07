package kr.forestsuite.gps

import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * 구역(다각형) 안에서 가장자리로부터 가장 먼 점과 그 거리(m).
 * 메모 글상자를 이 점을 중심으로, 이 거리(원) 안에 들어가는 크기로만 그리면 상자가 늘 구역 안에 있음.
 */
object Inside {
    data class Spot(val lat: Double, val lon: Double, val radiusM: Double)

    /** pts = (위도, 경도) 목록. 닫혀 있지 않아도 닫아서 봄 */
    fun spot(pts: List<Pair<Double, Double>>): Spot? {
        if (pts.size < 3) return null
        val lat0 = pts.sumOf { it.first } / pts.size
        val lon0 = pts.sumOf { it.second } / pts.size
        val kx = 111_320.0 * cos(Math.toRadians(lat0))
        val ky = 110_540.0
        val xs = pts.map { (it.second - lon0) * kx }
        val ys = pts.map { (it.first - lat0) * ky }
        var x0 = xs.min(); var x1 = xs.max(); var y0 = ys.min(); var y1 = ys.max()
        var bx = 0.0; var by = 0.0; var best = -1.0
        // 바둑판으로 훑고, 가장 좋은 칸 둘레를 점점 촘촘히 (3번)
        repeat(3) {
            val n = 24
            val sx = (x1 - x0) / n; val sy = (y1 - y0) / n
            for (i in 0..n) for (j in 0..n) {
                val x = x0 + i * sx; val y = y0 + j * sy
                if (!inside(xs, ys, x, y)) continue
                val d = edge(xs, ys, x, y)
                if (d > best) { best = d; bx = x; by = y }
            }
            if (best < 0) return null
            val w = max(sx, sy) * 2
            x0 = bx - w; x1 = bx + w; y0 = by - w; y1 = by + w
        }
        return Spot(lat0 + by / ky, lon0 + bx / kx, best)
    }

    private fun inside(xs: List<Double>, ys: List<Double>, x: Double, y: Double): Boolean {
        var c = false
        var j = xs.size - 1
        for (i in xs.indices) {
            if ((ys[i] > y) != (ys[j] > y) && x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]) c = !c
            j = i
        }
        return c
    }

    private fun edge(xs: List<Double>, ys: List<Double>, x: Double, y: Double): Double {
        var d = Double.MAX_VALUE
        var j = xs.size - 1
        for (i in xs.indices) {
            d = min(d, seg(x, y, xs[j], ys[j], xs[i], ys[i]))
            j = i
        }
        return d
    }

    private fun seg(px: Double, py: Double, ax: Double, ay: Double, bx: Double, by: Double): Double {
        val dx = bx - ax; val dy = by - ay
        val l = dx * dx + dy * dy
        val t = if (l == 0.0) 0.0 else (((px - ax) * dx + (py - ay) * dy) / l).coerceIn(0.0, 1.0)
        return hypot(px - (ax + t * dx), py - (ay + t * dy))
    }

    /**
     * 반지름 r(px) 원 안에 들어가는 글자 크기. 글 너비(글자 크기 1 기준) w1, 줄 수 lines, 여백 비율 pad.
     * 상자 = (w1·s + 2·pad·s) × (lines·1.25·s + 2·pad·s), 대각선 절반 ≤ r
     */
    fun fitSize(rPx: Double, w1: Double, lines: Int, pad: Double = 0.35): Double {
        val bw = w1 + 2 * pad
        val bh = lines * 1.25 + 2 * pad
        return 2 * rPx / sqrt(bw * bw + bh * bh)
    }
}
