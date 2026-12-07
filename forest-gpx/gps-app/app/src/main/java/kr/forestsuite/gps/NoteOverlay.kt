package kr.forestsuite.gps

import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Point
import android.graphics.RectF
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Overlay
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min

/**
 * 구역 메모 글상자. 늘 구역 안쪽에만: 구역 안 가장 넓은 자리(Inside.spot)를 중심으로,
 * 그 자리 원 안에 들어가는 크기로 그림 → 지도를 축소하면 같이 작아지고, 너무 작아지면 안 그림.
 */
class NoteOverlay(
    private val spot: Inside.Spot,
    private val text: String,
    private val textColor: Int,
    private val bgColor: Int,
    private val density: Float,
) : Overlay() {
    private val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = textColor; isFakeBoldText = true; textAlign = Paint.Align.CENTER }
    private val bg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = bgColor }
    private val center = GeoPoint(spot.lat, spot.lon)
    private val edge = GeoPoint(spot.lat, spot.lon + spot.radiusM / (111_320.0 * cos(Math.toRadians(spot.lat))))
    private val a = Point()
    private val b = Point()

    // 한 줄 / 두 줄(가운데 띄어쓰기에서 나눔) 중 글자를 더 크게 쓸 수 있는 것
    private val layouts: List<List<String>> = buildList {
        add(listOf(text))
        if (text.length >= 4) {
            val mid = text.length / 2
            val sp = text.indices.filter { text[it] == ' ' }.minByOrNull { kotlin.math.abs(it - mid) }
            val cut = sp ?: mid
            val l1 = text.substring(0, cut).trim(); val l2 = text.substring(cut).trim()
            if (l1.isNotEmpty() && l2.isNotEmpty()) add(listOf(l1, l2))
        }
    }

    override fun draw(c: Canvas, map: MapView, shadow: Boolean) {
        if (shadow || !isEnabled) return
        val pj = map.projection
        pj.toPixels(center, a)
        pj.toPixels(edge, b)
        val r = hypot((b.x - a.x).toDouble(), (b.y - a.y).toDouble()) * 0.92
        p.textSize = 1f
        var best = 0.0
        var lines = layouts[0]
        for (l in layouts) {
            val w1 = l.maxOf { p.measureText(it).toDouble() }
            val s = Inside.fitSize(r, w1, l.size)
            if (s > best) { best = s; lines = l }
        }
        val ts = min(best, 15.0 * density)
        if (ts < 7 * density) return   // 너무 작으면 안 그림 (구역 밖으로 삐져나오지 않게)
        p.textSize = ts.toFloat()
        val pad = 0.35f * p.textSize
        val lh = 1.25f * p.textSize
        val w = lines.maxOf { p.measureText(it) } + 2 * pad
        val h = lines.size * lh + 2 * pad
        val box = RectF(a.x - w / 2, a.y - h / 2, a.x + w / 2, a.y + h / 2)
        c.drawRoundRect(box, pad, pad, bg)
        val fm = p.fontMetrics
        lines.forEachIndexed { i, s ->
            val cy = box.top + pad + lh * i + lh / 2 - (fm.ascent + fm.descent) / 2
            c.drawText(s, a.x.toFloat(), cy, p)
        }
    }
}
