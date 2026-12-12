package kr.forestsuite.gps

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.drawable.BitmapDrawable
import android.graphics.drawable.Drawable
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import androidx.appcompat.app.AlertDialog
import android.widget.ImageButton
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import org.osmdroid.config.Configuration
import org.osmdroid.events.DelayedMapListener
import org.osmdroid.events.MapListener
import org.osmdroid.events.ScrollEvent
import org.osmdroid.events.ZoomEvent
import org.osmdroid.tileprovider.MapTileProviderBasic
import org.osmdroid.tileprovider.tilesource.OnlineTileSourceBase
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.util.MapTileIndex
import org.osmdroid.views.CustomZoomButtonsController
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Overlay
import org.osmdroid.views.overlay.Polygon
import org.osmdroid.views.overlay.Polyline
import org.osmdroid.views.overlay.TilesOverlay
import org.osmdroid.views.overlay.mylocation.GpsMyLocationProvider
import org.osmdroid.views.overlay.mylocation.MyLocationNewOverlay
import java.io.File
import java.io.IOException
import java.io.InputStream
import kotlin.concurrent.thread

/**
 * 근로자 지도. 이 화면이 보일 때만 지도·현재 위치 표시가 움직이고,
 * 닫거나 화면을 끄면(onPause) 모두 멈춘다 — 위치 기록(TrackingService)은 따로 계속.
 *  - 바탕: 구글 위성 XYZ (폰이 직접 받음)
 *  - 지번: NAS 서버가 브이월드 지적도를 받아 줌 (15~19단계), 필지 바탕색은 여기서 지움
 *  - 리 경계: NAS 서버가 브이월드 리 경계를 받아 줌 (12단계부터)
 *  - 작업구역: 관리자가 이 사람에게 고른 경계 트랙만 (안 골랐으면 사업 경계 전체)
 *  - 도면: 사무실이 이 사람에게 허용한 도면만 (그림 조각 또는 선·글자, DrawLayers.kt)
 */
class MapActivity : AppCompatActivity() {
    private lateinit var prefs: Prefs
    private lateinit var map: MapView
    private lateinit var myLoc: MyLocationNewOverlay
    private var cadOverlay: TilesOverlay? = null
    private val zoneOverlays = mutableListOf<Overlay>()
    private val riOverlays = mutableListOf<Overlay>()
    private var pid = ""
    private var pname = ""
    private var mapKey = ""
    private var vworld = true
    private var offline = false
    private var riSeq = 0
    private var riErr = ""
    private var showZones = true
    private var draws: List<DrawInfo> = emptyList()
    private val drawShapes = mutableMapOf<Int, List<Overlay>>()   // 켜진 도면의 그림 조각·선
    private val drawTexts = mutableMapOf<Int, List<Overlay>>()    // 선·글자 도면의 글자 (덜 확대되면 숨김)

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        prefs = Prefs(this)
        Configuration.getInstance().apply {
            userAgentValue = BuildConfig.APPLICATION_ID + "/" + BuildConfig.VERSION_NAME
            osmdroidBasePath = File(cacheDir, "osmdroid")
            osmdroidTileCache = File(cacheDir, "osmdroid/tiles")
            expirationOverrideDuration = 30L * 24 * 3600 * 1000  // 받은 지도 타일 30일 보관 (같은 현장 다시 볼 때 안 받음)
        }
        setContentView(R.layout.activity_map)
        padSystemBars()
        pid = intent.getStringExtra("project_id").orEmpty()
        pname = intent.getStringExtra("project_name").orEmpty()

        map = findViewById(R.id.map)
        map.setTileSource(GoogleSat)
        map.setMultiTouchControls(true)
        map.zoomController.setVisibility(CustomZoomButtonsController.Visibility.NEVER)
        map.minZoomLevel = 6.0
        map.maxZoomLevel = 21.0
        map.isTilesScaledToDpi = true
        map.controller.setZoom(9.0)
        map.controller.setCenter(GeoPoint(37.9, 127.6))

        myLoc = MyLocationNewOverlay(GpsMyLocationProvider(this), map)
        myLoc.isDrawAccuracyEnabled = true
        map.overlays.add(myLoc)

        findViewById<Button>(R.id.mBack).setOnClickListener { finish() }
        findViewById<ImageButton>(R.id.mGps).setOnClickListener { goToMe() }
        chip(R.id.mCad, { prefs.mapCad }) { prefs.mapCad = it; setCad() }
        chip(R.id.mRi, { prefs.mapRi }) { prefs.mapRi = it; loadRi() }
        chip(R.id.mZone, { showZones }) { showZones = it; zoneOverlays.forEach { o -> o.isEnabled = it }; map.invalidate() }
        findViewById<TextView>(R.id.mDraw).apply {
            setOnClickListener { if (draws.size == 1) toggleDraw(draws[0].id) else drawDialog() }
            setOnLongClickListener { drawDialog(); true }
        }

        map.addMapListener(DelayedMapListener(object : MapListener {
            override fun onScroll(e: ScrollEvent?): Boolean { loadRi(); note(); return false }
            override fun onZoom(e: ZoomEvent?): Boolean { loadRi(); drawTextsShow(); note(); return false }
        }, 500))

        title()
        prefs.zonesCache(pid).takeIf { it.isNotEmpty() }?.let { runCatching { showZonesJson(JSONObject(it), fit = true) } }
        loadZones()
        prefs.drawingsCache(pid).takeIf { it.isNotEmpty() }?.let { runCatching { showDrawings(parseDrawings(JSONObject(it)), fresh = false) } }
        loadDrawings()
    }

    override fun onResume() {
        super.onResume()
        map.onResume()
        if (hasLocation()) myLoc.enableMyLocation()
    }

    override fun onPause() {
        myLoc.disableMyLocation()   // 지도를 닫거나 화면을 끄면 지도용 위치 받기는 멈춤
        map.onPause()
        super.onPause()
    }

    override fun onDestroy() {
        map.onDetach()
        super.onDestroy()
    }

    // ── 위쪽 켜고 끄기 버튼 ──
    private fun chip(id: Int, get: () -> Boolean, set: (Boolean) -> Unit) {
        val v = findViewById<TextView>(id)
        fun paint() {
            val on = get()
            v.setBackgroundResource(if (on) R.drawable.chip_on else R.drawable.chip_off)
            v.setTextColor(if (on) Color.WHITE else ContextCompat.getColor(this, R.color.ink))
        }
        paint()
        v.setOnClickListener { set(!get()); paint(); note() }
    }

    private fun title() {
        findViewById<TextView>(R.id.mTitle).text = pname.ifEmpty { "사업 미지정" }
    }

    private fun note() {
        val msg = buildList {
            if (pid.isEmpty()) add("사업을 고르면 작업구역이 보입니다")
            if (offline) add("통신이 안 돼 저장해 둔 구역을 보여 줍니다")
            if (prefs.mapCad || prefs.mapRi) {
                if (!vworld) add("지번·리 경계: 서버 준비 안 됨 (사무실에 알려 주세요)")
                else {
                    if (prefs.mapCad && map.zoomLevelDouble < CAD_MIN) add("지번은 더 확대하면 보입니다")
                    if (prefs.mapRi && map.zoomLevelDouble < RI_MIN) add("리 경계는 더 확대하면 보입니다")
                    if (prefs.mapRi && riErr.isNotEmpty()) add(riErr)
                }
            }
        }
        val t = findViewById<TextView>(R.id.mNote)
        t.text = msg.joinToString("\n")
        t.visibility = if (msg.isEmpty()) View.GONE else View.VISIBLE
    }

    // ── 현재 위치 버튼 ──
    private fun goToMe() {
        if (!hasLocation()) { toast("위치 권한이 필요합니다 (첫 화면 '설정 고치기')"); return }
        myLoc.enableMyLocation()
        val p = myLoc.myLocation
        if (p != null) map.controller.animateTo(p, maxOf(map.zoomLevelDouble, 17.0), 600L)
        else {
            toast("위치를 찾는 중입니다… (하늘이 보이는 곳에서 잠시 기다리세요)")
            myLoc.runOnFirstFix { runOnUiThread { myLoc.myLocation?.let { map.controller.animateTo(it, 17.0, 600L) } } }
        }
    }

    private fun hasLocation() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

    // ── 작업구역 ──
    private fun loadZones() {
        if (pid.isEmpty() || !prefs.enrolled) { note(); return }
        thread {
            try {
                val r = Api.zones(prefs.server, prefs.token, pid)
                prefs.setZonesCache(pid, r.toString())
                runOnUiThread { if (!isDestroyed) { offline = false; showZonesJson(r, fit = zoneOverlays.isEmpty()) } }
            } catch (e: ApiError) {
                runOnUiThread { if (!isDestroyed) { toast(e.message ?: "작업구역을 받지 못했습니다"); note() } }
            } catch (e: IOException) {
                runOnUiThread { if (!isDestroyed) { offline = true; note() } }
            }
        }
    }

    private fun showZonesJson(r: JSONObject, fit: Boolean) {
        mapKey = r.optString("map_key")
        vworld = r.optBoolean("vworld", true)
        r.optJSONObject("project")?.optString("name")?.takeIf { it.isNotEmpty() }?.let { pname = it }
        zoneOverlays.forEach { map.overlays.remove(it) }
        zoneOverlays.clear()
        val tracks = r.optJSONArray("tracks") ?: JSONArray()
        val all = mutableListOf<GeoPoint>()
        for (i in 0 until tracks.length()) {
            val t = tracks.getJSONObject(i)
            val c = t.getJSONArray("coords")
            val pts = (0 until c.length()).map { c.getJSONArray(it).let { a -> GeoPoint(a.getDouble(0), a.getDouble(1)) } }
            if (pts.size < 2) continue
            all += pts
            val closed = pts.size > 3 && pts.first().distanceToAsDouble(pts.last()) < 0.5
            // 구역 색: 관리자가 고른 색, 없으면 노랑
            val col = runCatching { Color.parseColor(t.optString("color")) }.getOrDefault(Color.rgb(255, 225, 77))
            val shape: Overlay = if (closed) Polygon(map).apply {
                points = pts
                fillPaint.color = Color.argb(60, Color.red(col), Color.green(col), Color.blue(col))
                outlinePaint.color = col
                outlinePaint.strokeWidth = 6f
                infoWindow = null
            } else Polyline(map).apply {
                setPoints(pts)
                outlinePaint.color = col
                outlinePaint.strokeWidth = 6f
                infoWindow = null
            }
            shape.isEnabled = showZones
            zoneOverlays += shape
            // 구역 이름은 안 보임. 관리자가 켜 둔 구역 메모만
            t.optString("note").trim().takeIf { it.isNotEmpty() }?.let { nt ->
                val bright = (Color.red(col) * 299 + Color.green(col) * 587 + Color.blue(col) * 114) / 1000 > 150
                // 메모는 늘 구역 안쪽에, 구역 크기에 맞춰 (축소하면 같이 작아지고 너무 작으면 숨김)
                Inside.spot(pts.map { it.latitude to it.longitude })?.let { sp ->
                    zoneOverlays += NoteOverlay(sp, nt, if (bright) Color.rgb(17, 17, 17) else Color.WHITE,
                        Color.argb(225, Color.red(col), Color.green(col), Color.blue(col)), resources.displayMetrics.density)
                        .also { it.isEnabled = showZones }
                }
            }
        }
        // 구역은 지번·리 경계 위, 내 위치 아래
        val at = map.overlays.indexOf(myLoc).coerceAtLeast(0)
        map.overlays.addAll(at, zoneOverlays)
        val limited = r.optBoolean("limited")
        val from = r.optString("zone_from")   // "개인" 또는 작업조 이름
        findViewById<TextView>(R.id.mTitle).text = pname.ifEmpty { "사업 미지정" } +
            if (tracks.length() == 0) " · 경계 없음"
            else " · 구역 ${tracks.length()}개" + when { !limited -> ""; from == "개인" || from.isEmpty() -> " (내 구역)"; else -> " ($from)" }
        if (fit && all.isNotEmpty()) map.post { map.zoomToBoundingBox(BoundingBox.fromGeoPoints(all).increaseByScale(1.2f), false) }
        setCad()
        loadRi()
        applyDraws()
        note()
        map.invalidate()
    }

    // ── 도면 (사무실이 허용한 것만, DrawLayers.kt) ──
    private fun loadDrawings() {
        if (pid.isEmpty() || !prefs.enrolled) return
        thread {
            try {
                val r = Api.drawings(prefs.server, prefs.token, pid)
                prefs.setDrawingsCache(pid, r.toString())
                val list = parseDrawings(r)
                runOnUiThread { if (!isDestroyed) showDrawings(list, fresh = true) }
            } catch (e: ApiError) {
                // 404 = 서버가 아직 도면 기능 전(0.5.0 아래) → 칩 숨김. 그 밖에는 조용히 (지도는 그대로)
                if (e.code == 404) runOnUiThread { if (!isDestroyed) showDrawings(emptyList(), fresh = true) }
            } catch (e: IOException) { /* 통신 안 됨: 저장해 둔 목록 그대로 */ }
        }
    }

    private fun showDrawings(list: List<DrawInfo>, fresh: Boolean) {
        val gone = draws.filter { o -> list.none { it.id == o.id && it.version == o.version } }
        gone.forEach { removeDraw(it.id) }
        if (fresh) {
            // 허용이 풀렸거나 지워진 도면: 켜짐에서 빼고 받아 둔 그림·파일도 지움
            val ids = list.map { it.id }.toSet()
            val lost = draws.filter { it.id !in ids }
            if (lost.isNotEmpty()) {
                prefs.drawOn = prefs.drawOn - lost.map { it.id }.toSet()
                lost.forEach { forgetDraw(it) }
            }
            gone.filter { it.id in ids }.forEach { forgetDraw(it) }  // 판이 바뀐 것: 옛 판 그림 지움
        }
        draws = list
        applyDraws()
    }

    private fun applyDraws() {
        for (d in draws) {
            val on = d.id in prefs.drawOn
            if (on && d.id !in drawShapes) addDraw(d) else if (!on && d.id in drawShapes) removeDraw(d.id)
        }
        paintDrawChip()
    }

    private fun paintDrawChip() {
        val v = findViewById<TextView>(R.id.mDraw)
        v.visibility = if (draws.isEmpty()) View.GONE else View.VISIBLE
        val n = draws.count { it.id in prefs.drawOn }
        v.text = if (draws.size > 1) "도면 $n/${draws.size}" else "도면"
        v.setBackgroundResource(if (n > 0) R.drawable.chip_on else R.drawable.chip_off)
        v.setTextColor(if (n > 0) Color.WHITE else ContextCompat.getColor(this, R.color.ink))
    }

    private fun toggleDraw(id: Int) {
        prefs.drawOn = if (id in prefs.drawOn) prefs.drawOn - id else prefs.drawOn + id
        applyDraws()
        map.invalidate()
    }

    /** 도면 위치: 작업구역 아래, 지번·리 경계 위 */
    private fun drawIndex(): Int {
        val z = zoneOverlays.firstOrNull()?.let { map.overlays.indexOf(it) } ?: -1
        return if (z >= 0) z else map.overlays.indexOf(myLoc).coerceAtLeast(0)
    }

    private fun addDraw(d: DrawInfo) {
        if (d.mode == "tiles") {
            if (mapKey.isEmpty()) return  // 작업구역을 받아야 열쇠가 생김 (받으면 다시 부름)
            val ov = TilesOverlay(MapTileProviderBasic(applicationContext, DrawSource(prefs.server, mapKey, d)), this).apply {
                loadingBackgroundColor = Color.TRANSPARENT
                loadingLineColor = Color.TRANSPARENT
            }
            drawShapes[d.id] = listOf(ov)
            map.overlays.add(drawIndex(), ov)
            map.invalidate()
            return
        }
        drawShapes[d.id] = emptyList()  // 받는 중 (두 번 받지 않게)
        val f = vectorFile(d)
        if (f.isFile) runCatching { JSONObject(f.readText()) }.getOrNull()?.let { putVector(d, it); return }
        thread {
            try {
                val fc = Api.drawingVector(prefs.server, prefs.token, d.id)
                f.parentFile?.mkdirs()
                f.writeText(fc.toString())
                runOnUiThread { if (!isDestroyed && d.id in prefs.drawOn && drawShapes[d.id]?.isEmpty() == true) putVector(d, fc) }
            } catch (e: ApiError) {
                runOnUiThread {
                    if (isDestroyed) return@runOnUiThread
                    drawShapes.remove(d.id)
                    if (e.code == 403 || e.code == 404) { prefs.drawOn = prefs.drawOn - d.id; paintDrawChip() }
                    toast("도면: ${e.message}")
                }
            } catch (e: IOException) {
                runOnUiThread { if (!isDestroyed) { drawShapes.remove(d.id); toast("통신이 안 돼 도면을 받지 못했습니다") } }
            }
        }
    }

    private fun putVector(d: DrawInfo, fc: JSONObject) {
        val (shapes, texts) = vectorOverlays(map, fc, resources.displayMetrics.density) { at, t, col -> label(at, t, col, plain = true) }
        drawShapes[d.id] = shapes
        drawTexts[d.id] = texts
        val at = drawIndex()
        map.overlays.addAll(at, shapes + texts)
        drawTextsShow()
        map.invalidate()
    }

    private fun drawTextsShow() {
        val on = map.zoomLevelDouble >= DRAW_TEXT_MIN
        drawTexts.values.forEach { l -> l.forEach { it.isEnabled = on } }
    }

    private fun removeDraw(id: Int) {
        (drawShapes.remove(id).orEmpty() + drawTexts.remove(id).orEmpty()).forEach {
            map.overlays.remove(it)
            if (it is TilesOverlay) it.onDetach(map)
        }
        map.invalidate()
    }

    private fun vectorFile(d: DrawInfo) = File(File(filesDir, "draw"), "${d.id}_v${d.version}.json")

    /** 그 도면의 받아 둔 그림 조각·선·글자 파일을 지움 */
    private fun forgetDraw(d: DrawInfo) {
        File(filesDir, "draw").listFiles { f -> f.name.startsWith("${d.id}_v") }?.forEach { it.delete() }
        runCatching { org.osmdroid.tileprovider.modules.SqlTileWriter().apply { purgeCache("Draw${d.id}v${d.version}"); onDetach() } }
    }

    /** 도면 목록 + 범례. 켜고 끄기 */
    private fun drawDialog() {
        if (draws.isEmpty()) return
        val d = resources.displayMetrics.density
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding((20 * d).toInt(), (8 * d).toInt(), (20 * d).toInt(), 0) }
        for (dr in draws) {
            box.addView(CheckBox(this).apply {
                text = dr.name + if (dr.mode == "vector") "  (선·글자)" else ""
                textSize = 16f
                isChecked = dr.id in prefs.drawOn
                setOnCheckedChangeListener { _, c ->
                    prefs.drawOn = if (c) prefs.drawOn + dr.id else prefs.drawOn - dr.id
                    applyDraws()
                }
            })
            for (l in dr.legend) {
                box.addView(LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = android.view.Gravity.CENTER_VERTICAL
                    setPadding((36 * d).toInt(), (2 * d).toInt(), 0, (2 * d).toInt())
                    addView(View(context).apply {
                        setBackgroundColor(l.color)
                        layoutParams = LinearLayout.LayoutParams((22 * d).toInt(), (l.widthPx * 1.5f * d).toInt().coerceAtLeast(2))
                    })
                    addView(TextView(context).apply {
                        text = l.name; textSize = 14f; setPadding((10 * d).toInt(), 0, 0, 0)
                        setTextColor(ContextCompat.getColor(context, R.color.ink))
                    })
                })
            }
        }
        AlertDialog.Builder(this).setTitle("도면").setView(android.widget.ScrollView(this).apply { addView(box) })
            .setPositiveButton("닫기", null).show()
    }

    // 지도 위 글자. plain = 바탕 없이 하얀 글자 + 검은 테두리 (리 이름, PC 와 같게) / 아니면 둥근 바탕 (구역 메모)
    private fun label(at: GeoPoint, text: String, color: Int, plain: Boolean = false, bgColor: Int = Color.argb(170, 20, 28, 24)): Marker {
        val d = resources.displayMetrics.density
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = (if (plain) 15 else 13) * d; this.color = color; isFakeBoldText = true }
        val pad = if (plain) 4 * d else 6 * d
        val w = (p.measureText(text) + pad * 2).toInt()
        val h = (p.textSize + 8 * d).toInt()
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        Canvas(bmp).apply {
            if (plain) {
                val edge = Paint(p).apply {
                    this.color = Color.BLACK; style = Paint.Style.STROKE; strokeWidth = 3 * d; strokeJoin = Paint.Join.ROUND
                }
                drawText(text, pad, h - 6 * d, edge)
            } else {
                drawRoundRect(0f, 0f, w.toFloat(), h.toFloat(), 4 * d, 4 * d, Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = bgColor })
            }
            drawText(text, pad, h - 6 * d, p)
        }
        return Marker(map).apply {
            position = at
            icon = BitmapDrawable(resources, bmp)
            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
            infoWindow = null
            setOnMarkerClickListener { _, _ -> true }
        }
    }

    // ── 지번 (NAS 서버 → 브이월드 지적도) ──
    private fun setCad() {
        val want = prefs.mapCad && mapKey.isNotEmpty() && vworld
        if (want && cadOverlay == null) {
            val src = CadSource(prefs.server, mapKey)
            val prov = MapTileProviderBasic(applicationContext, src)
            cadOverlay = TilesOverlay(prov, this).apply {
                loadingBackgroundColor = Color.TRANSPARENT
                loadingLineColor = Color.TRANSPARENT
            }
            map.overlays.add(0, cadOverlay)
        }
        cadOverlay?.isEnabled = want
        map.invalidate()
    }

    // ── 리 경계 (NAS 서버 → 브이월드) ──
    private fun loadRi() {
        val want = prefs.mapRi && vworld && prefs.enrolled && map.zoomLevelDouble >= RI_MIN
        if (!want) {
            riOverlays.forEach { it.isEnabled = false }; map.invalidate(); return
        }
        val bb = map.boundingBox
        val seq = ++riSeq
        thread {
            val r = try { Api.ri(prefs.server, prefs.token, bb.lonWest, bb.latSouth, bb.lonEast, bb.latNorth) }
                    catch (e: ApiError) { runOnUiThread { riErr = if (e.code == 400) "" else "리 경계: ${e.message}"; note() }; return@thread }
                    catch (e: IOException) { return@thread }
            runOnUiThread { if (!isDestroyed && seq == riSeq) { riErr = ""; drawRi(r.optJSONArray("features") ?: JSONArray()) } }
        }
    }

    private fun drawRi(fs: JSONArray) {
        riOverlays.forEach { map.overlays.remove(it) }
        riOverlays.clear()
        for (i in 0 until fs.length()) {
            val f = fs.getJSONObject(i)
            val rings = f.optJSONArray("rings") ?: continue
            var biggest: List<GeoPoint> = emptyList()
            for (k in 0 until rings.length()) {
                val ring = rings.getJSONArray(k)
                val pts = (0 until ring.length()).map { ring.getJSONArray(it).let { a -> GeoPoint(a.getDouble(0), a.getDouble(1)) } }
                if (pts.size > biggest.size) biggest = pts
                riOverlays += Polyline(map).apply {
                    setPoints(pts)
                    // PC 와 같게 하얀 점선
                    outlinePaint.color = Color.WHITE
                    outlinePaint.strokeWidth = 3 * resources.displayMetrics.density
                    outlinePaint.strokeCap = Paint.Cap.BUTT
                    outlinePaint.pathEffect = DashPathEffect(floatArrayOf(12f, 8f).map { it * resources.displayMetrics.density }.toFloatArray(), 0f)
                    infoWindow = null
                }
            }
            val nm = f.optString("name")
            if (nm.isNotEmpty() && biggest.isNotEmpty()) riOverlays += label(BoundingBox.fromGeoPoints(biggest).centerWithDateLine, nm, Color.WHITE, plain = true)
        }
        // 리 경계는 지번 위, 작업구역 아래
        val at = (if (cadOverlay != null) map.overlays.indexOf(cadOverlay) + 1 else 0).coerceAtLeast(0)
        map.overlays.addAll(at, riOverlays)
        map.invalidate()
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_SHORT).show()

    companion object {
        const val CAD_MIN = 15.0
        const val RI_MIN = 12.0
        const val DRAW_TEXT_MIN = 16.0
    }
}

/** 구글 위성 (XYZ, 키 없음) — PC 프로그램의 '구글 위성 (XYZ)'와 같은 주소 */
object GoogleSat : OnlineTileSourceBase(
    "GoogleSatXyz2x", 0, 21, 256, ".jpg",
    arrayOf("https://mt0.google.com", "https://mt1.google.com", "https://mt2.google.com", "https://mt3.google.com")
) {
    override fun getTileURLString(i: Long): String =
        "$baseUrl/vt/lyrs=s&x=${MapTileIndex.getX(i)}&y=${MapTileIndex.getY(i)}&z=${MapTileIndex.getZoom(i)}&scale=2"  // 512px (폰 화면에서 또렷하게)
}

/** 지번 (NAS 서버가 브이월드 연속지적도를 받아 줌). 받은 그림의 필지 바탕색은 지우고 선·지번만 남김 */
class CadSource(server: String, private val key: String) : OnlineTileSourceBase(
    "NasJibunV1", MapActivity.CAD_MIN.toInt(), 19, 256, ".png", arrayOf(server.trimEnd('/'))
) {
    override fun getTileURLString(i: Long): String =
        "$baseUrl/api/w/tiles/cad/${MapTileIndex.getZoom(i)}/${MapTileIndex.getX(i)}/${MapTileIndex.getY(i)}.png?k=$key"

    override fun getDrawable(aFileInputStream: InputStream?): Drawable? {
        val bmp = try { BitmapFactory.decodeStream(aFileInputStream, null, BitmapFactory.Options().apply { inMutable = true }) }
                  catch (e: OutOfMemoryError) { null } ?: return null
        return BitmapDrawable(null as android.content.res.Resources?, TileClean.strip(bmp))
    }

    override fun getDrawable(aFilePath: String?): Drawable? =
        aFilePath?.let { p -> runCatching { File(p).inputStream().use { getDrawable(it) } }.getOrNull() }
}
