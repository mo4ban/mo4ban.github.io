package kr.forestsuite.gps

import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject
import org.osmdroid.tileprovider.tilesource.OnlineTileSourceBase
import org.osmdroid.util.GeoPoint
import org.osmdroid.util.MapTileIndex
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Overlay
import org.osmdroid.views.overlay.Polygon
import org.osmdroid.views.overlay.Polyline

/**
 * 도면 겹쳐 보기: 사무실이 이 사람에게 허용한 도면 (사업별).
 *  - 그림 조각(tiles): NAS 가 주는 투명 PNG 타일을 위성 위에 얹음 (색은 PC 가 이미 칠함)
 *  - 선·글자(vector): GeoJSON 을 받아 폰에서 그림 (레이어별 색·굵기는 서버가 styles 로 줌)
 */
data class LegendItem(val name: String, val color: Int, val widthPx: Float)

data class DrawInfo(val id: Int, val name: String, val mode: String, val version: Int, val legend: List<LegendItem>)

val WIDTH_PX = mapOf("thin" to 1f, "normal" to 2f, "bold" to 3.5f)

/** "#RRGGBB" → 불투명 색. 없거나 이상하면 흰색 (위성 위에서 보이게) */
fun hexColor(s: String?): Int {
    val h = s?.trim()?.removePrefix("#") ?: ""
    if (h.length != 6) return 0xFFFFFFFF.toInt()
    val v = h.toLongOrNull(16) ?: return 0xFFFFFFFF.toInt()
    return (0xFF000000L or v).toInt()
}

fun parseDrawings(j: JSONObject): List<DrawInfo> {
    val a = j.optJSONArray("drawings") ?: return emptyList()
    return (0 until a.length()).map { i ->
        val d = a.getJSONObject(i)
        val lg = d.optJSONArray("legend") ?: JSONArray()
        DrawInfo(
            d.getInt("id"), d.optString("name"), d.optString("mode", "tiles"), d.optInt("version"),
            (0 until lg.length()).map { k ->
                val l = lg.getJSONObject(k)
                LegendItem(l.optString("name"), hexColor(l.optString("color")), WIDTH_PX[l.optString("width")] ?: 2f)
            }
        )
    }
}

fun drawTileUrl(server: String, id: Int, version: Int, key: String, z: Int, x: Int, y: Int): String =
    "${server.trimEnd('/')}/api/w/drawings/$id/t/$z/$x/$y.png?k=$key&v=$version"

/** 그림 조각. 이름에 판 번호가 있어 다시 올리면 옛 그림 보관분을 쓰지 않음 */
class DrawSource(private val server: String, private val key: String, private val info: DrawInfo) : OnlineTileSourceBase(
    "Draw${info.id}v${info.version}", 14, 19, 256, ".png", arrayOf(server.trimEnd('/'))
) {
    override fun getTileURLString(i: Long): String =
        drawTileUrl(server, info.id, info.version, key, MapTileIndex.getZoom(i), MapTileIndex.getX(i), MapTileIndex.getY(i))
}

/**
 * 선·글자 GeoJSON → 지도 겹침들. 글자는 text 목록으로 따로 돌려줌 (확대가 덜 되면 숨기려고).
 * label: 글자 표시를 만드는 함수 (MapActivity 의 바탕 없는 글자와 같은 모양)
 */
fun vectorOverlays(
    map: MapView, fc: JSONObject, density: Float, label: (GeoPoint, String, Int) -> Overlay
): Pair<List<Overlay>, List<Overlay>> {
    val styles = fc.optJSONObject("styles") ?: JSONObject()
    val shapes = mutableListOf<Overlay>()
    val texts = mutableListOf<Overlay>()
    val feats = fc.optJSONArray("features") ?: return shapes to texts
    fun style(layer: String): Pair<Int, Float> {
        val s = styles.optJSONObject(layer)
        return hexColor(s?.optString("color")) to (WIDTH_PX[s?.optString("width")] ?: 2f) * density
    }
    fun pts(a: JSONArray) = (0 until a.length()).map { a.getJSONArray(it).let { p -> GeoPoint(p.getDouble(1), p.getDouble(0)) } }
    for (i in 0 until feats.length()) {
        val f = feats.optJSONObject(i) ?: continue
        val p = f.optJSONObject("properties") ?: continue
        val g = f.optJSONObject("geometry") ?: continue
        val (col, w) = style(p.optString("layer"))
        when (p.optString("kind")) {
            "text" -> {
                val c = g.optJSONArray("coordinates") ?: continue
                val t = p.optString("text").replace('\n', ' ').trim()
                if (t.isNotEmpty()) texts += label(GeoPoint(c.getDouble(1), c.getDouble(0)), t, col)
            }
            "area" -> {
                val rings = g.optJSONArray("coordinates") ?: continue
                if (rings.length() == 0) continue
                shapes += Polygon(map).apply {
                    points = pts(rings.getJSONArray(0))
                    setHoles((1 until rings.length()).map { pts(rings.getJSONArray(it)) })
                    fillPaint.color = Color.argb(0x22, Color.red(col), Color.green(col), Color.blue(col))
                    outlinePaint.color = col
                    outlinePaint.strokeWidth = w
                    infoWindow = null
                }
            }
            else -> {
                val c = g.optJSONArray("coordinates") ?: continue
                if (c.length() < 2) continue
                shapes += Polyline(map).apply {
                    setPoints(pts(c))
                    outlinePaint.color = col
                    outlinePaint.strokeWidth = w
                    infoWindow = null
                }
            }
        }
    }
    return shapes to texts
}
