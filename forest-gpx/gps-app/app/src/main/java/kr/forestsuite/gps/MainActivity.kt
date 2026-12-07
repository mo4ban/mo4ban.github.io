package kr.forestsuite.gps

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.view.View
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.Spinner
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    private lateinit var prefs: Prefs
    private lateinit var store: Store
    private val h = Handler(Looper.getMainLooper())
    private var projects: List<Pair<String, String>> = emptyList()   // (id, 이름)
    private val refresher = object : Runnable {
        override fun run() { render(); h.postDelayed(this, 5000) }
    }

    private fun <T : View> v(id: Int): T = findViewById(id)

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        setContentView(R.layout.activity_main)
        padSystemBars()
        prefs = Prefs(this)
        store = Store.get(this)
        TrackingService.channels(this)

        v<Button>(R.id.eGo).setOnClickListener { enroll() }
        v<Button>(R.id.hToggle).setOnClickListener { toggle() }
        v<Button>(R.id.hSend).setOnClickListener { SyncWorker.now(this); toast("보내는 중… 통신이 되면 바로 보냅니다") }
        v<Button>(R.id.cFix).setOnClickListener { fixSettings() }
        v<Button>(R.id.bResume).setOnClickListener { startTracking() }
        v<Button>(R.id.bEnd).setOnClickListener { TrackingService.stop(this); render() }
        v<Button>(R.id.hMap).setOnClickListener { openMap() }
        v<EditText>(R.id.eServer).setText(prefs.server)
    }

    override fun onResume() {
        super.onResume()
        loadProjects()
        if (prefs.enrolled) refreshMe()
        h.post(refresher)
    }

    override fun onPause() {
        h.removeCallbacks(refresher)
        super.onPause()
    }

    // ── 등록 ──
    private fun enroll() {
        val server = Batch.normalizeServer(v<EditText>(R.id.eServer).text.toString())
        val phone = Batch.digits(v<EditText>(R.id.ePhone).text.toString())
        val code = Batch.digits(v<EditText>(R.id.eCode).text.toString())
        val msg = v<TextView>(R.id.eMsg)
        if (server.isEmpty() || phone.length < 10 || code.length != 6) {
            msg.text = "서버 주소, 휴대폰 번호, 6자리 등록코드를 모두 넣으세요"; return
        }
        val btn = v<Button>(R.id.eGo)
        btn.isEnabled = false; msg.text = "등록 중…"
        thread {
            val err = try {
                val r = Api.enroll(server, phone, code, "${Build.MANUFACTURER} ${Build.MODEL}", BuildConfig.VERSION_NAME)
                prefs.server = server
                prefs.token = r.getString("token")
                prefs.workerName = r.getJSONObject("worker").optString("name")
                prefs.revoked = false
                null
            } catch (e: ApiError) { e.message } catch (e: IOException) { "서버에 연결할 수 없습니다. 주소와 인터넷을 확인하세요" }
            runOnUiThread {
                btn.isEnabled = true
                if (err != null) msg.text = err
                else { msg.text = ""; refreshMe(); askPermissions(); render() }
            }
        }
    }

    // ── 배정 사업 ──
    private fun refreshMe() = thread {
        try {
            val r = Api.me(prefs.server, prefs.token)
            prefs.workerName = r.getJSONObject("worker").optString("name")
            prefs.projectsJson = r.getJSONArray("projects").toString()
            runOnUiThread { loadProjects(); render() }
        } catch (e: ApiError) {
            if (e.code == 401) { prefs.revoked = true; runOnUiThread { render() } }
        } catch (_: Exception) { /* 통신 안 됨: 저장해 둔 목록 사용 */ }
    }

    private fun loadProjects() {
        val arr = try { JSONArray(prefs.projectsJson) } catch (e: Exception) { JSONArray() }
        projects = (0 until arr.length()).map { arr.getJSONObject(it).let { o -> o.getString("id") to o.optString("name") } }
        val names = projects.map { it.second } + "사업 미지정 (나중에 사무실에서 연결)"
        val sp = v<Spinner>(R.id.hProject)
        val prev = sp.selectedItemPosition
        sp.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, names)
        val idx = projects.indexOfFirst { it.first == prefs.lastProject }
        sp.setSelection(if (idx >= 0) idx else if (prev in names.indices) prev else 0)
        v<TextView>(R.id.hProjNote).text =
            if (projects.isEmpty()) "오늘 배정된 사업이 없습니다. 사무실에 배정을 부탁하거나 미지정으로 시작하세요" else ""
    }

    // ── 작업 시작 / 종료 ──
    private fun toggle() {
        if (store.openSession() != null) {
            AlertDialog.Builder(this).setMessage("작업을 끝낼까요?")
                .setPositiveButton("작업 종료") { _, _ -> TrackingService.stop(this); h.postDelayed({ render() }, 300) }
                .setNegativeButton("취소", null).show()
            return
        }
        if (!hasLocation()) { askPermissions(); return }
        val pos = v<Spinner>(R.id.hProject).selectedItemPosition
        val p = projects.getOrNull(pos)
        prefs.lastProject = p?.first ?: ""
        store.startSession(p?.first, p?.second ?: "", System.currentTimeMillis())
        startTracking()
    }

    private fun startTracking() {
        if (!hasLocation()) { askPermissions(); return }
        TrackingService.start(this)
        h.postDelayed({ render() }, 500)
    }

    // ── 지도 (기록 중이면 그 사업, 아니면 고른 사업) ──
    private fun openMap() {
        val open = store.openSession()
        val p = if (open != null) open.projectId?.let { it to open.projectName }
                else projects.getOrNull(v<Spinner>(R.id.hProject).selectedItemPosition)
        if (p == null) { toast("배정된 사업을 고르면 그 사업의 작업구역이 지도에 보입니다"); }
        startActivity(Intent(this, MapActivity::class.java)
            .putExtra("project_id", p?.first ?: "").putExtra("project_name", p?.second ?: ""))
    }

    // ── 화면 ──
    private fun render() {
        val enrolled = prefs.enrolled
        v<View>(R.id.enroll).visibility = if (enrolled) View.GONE else View.VISIBLE
        v<View>(R.id.home).visibility = if (enrolled) View.VISIBLE else View.GONE
        if (!enrolled) {
            if (prefs.revoked) v<TextView>(R.id.eMsg).text = "사무실에서 이 폰 연결을 끊었습니다. 새 등록코드를 받아 다시 등록하세요"
            return
        }
        v<TextView>(R.id.hWho).text = "${prefs.workerName} 님 · ${prefs.server.removePrefix("https://")}"
        val open = store.openSession()
        val running = TrackingService.running
        val tf = SimpleDateFormat("HH:mm", Locale.KOREA)

        v<View>(R.id.broken).visibility = if (open != null && !running) View.VISIBLE else View.GONE
        if (open != null && !running) {
            val last = open.lastT?.let { tf.format(Date(it)) } ?: tf.format(Date(open.startedAt))
            v<TextView>(R.id.brokenTxt).text = "${last} 이후 기록이 없습니다 (폰이 앱을 멈췄을 수 있음). 계속 일하는 중이면 '이어서 기록'"
        }
        v<Spinner>(R.id.hProject).isEnabled = open == null
        val st = v<TextView>(R.id.hState)
        val det = v<TextView>(R.id.hDetail)
        val btn = v<Button>(R.id.hToggle)
        if (open != null) {
            st.text = if (running) "● 기록 중" else "기록 멈춤"
            st.setTextColor(ContextCompat.getColor(this, if (running) R.color.pine else R.color.caution))
            val acc = open.lastAcc?.let { " · 정확도 ${it.toInt()}m" } ?: ""
            val lastFix = open.lastT?.let { " · 마지막 ${tf.format(Date(it))}" } ?: " · 위치 찾는 중…"
            det.text = "${open.projectName.ifEmpty { "사업 미지정" }}\n${tf.format(Date(open.startedAt))} 시작 · 위치 ${open.points}개$lastFix$acc"
            btn.text = "작업 종료"; btn.setBackgroundResource(R.drawable.btn_red)
        } else {
            st.text = "쉬는 중"; st.setTextColor(ContextCompat.getColor(this, R.color.ink2))
            det.text = "작업을 시작하면 상단 알림이 떠 있는 동안만 위치를 기록합니다 (최대 10시간)"
            btn.text = "작업 시작"; btn.setBackgroundResource(R.drawable.btn_pine)
        }

        val unsent = store.unsentCount()
        val ok = store.meta("last_sync_ok")?.toLongOrNull()
        val err = store.meta("last_sync_err").orEmpty()
        val okTxt = ok?.let { "마지막 보냄 " + SimpleDateFormat("M/d HH:mm", Locale.KOREA).format(Date(it)) } ?: "아직 보낸 적 없음"
        v<TextView>(R.id.hSync).text = buildString {
            append(if (unsent == 0) "모두 보냄" else "못 보낸 위치 ${unsent}개 (폰에 안전하게 저장됨)")
            append("\n").append(okTxt)
            if (err.isNotEmpty() && unsent > 0) append("\n").append(err)
        }

        val perm = v<TextView>(R.id.cPerm)
        val batt = v<TextView>(R.id.cBatt)
        val locOk = hasLocation()
        val notiOk = Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        val battOk = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)
        perm.text = (if (locOk) "✓ 위치 권한" else "✗ 위치 권한 필요 (정확한 위치)") + "   " + (if (notiOk) "✓ 알림" else "✗ 알림 권한 필요")
        batt.text = if (battOk) "✓ 배터리 절약 예외" else "✗ 배터리 절약 예외 필요 (안 하면 화면이 꺼졌을 때 기록이 끊길 수 있음)"
        perm.setTextColor(ContextCompat.getColor(this, if (locOk && notiOk) R.color.ink2 else R.color.red))
        batt.setTextColor(ContextCompat.getColor(this, if (battOk) R.color.ink2 else R.color.red))
        v<View>(R.id.cFix).visibility = if (locOk && notiOk && battOk) View.GONE else View.VISIBLE
    }

    // ── 권한 ──
    private fun hasLocation() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun askPermissions() {
        val want = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= 33) want += Manifest.permission.POST_NOTIFICATIONS
        ActivityCompat.requestPermissions(this, want.toTypedArray(), 1)
    }

    override fun onRequestPermissionsResult(rc: Int, perms: Array<out String>, res: IntArray) {
        super.onRequestPermissionsResult(rc, perms, res)
        render()
    }

    @SuppressLint("BatteryLife")
    private fun fixSettings() {
        val notiOk = Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        when {
            !hasLocation() || !notiOk -> {
                // 두 번 거절하면 시스템 창이 안 뜨므로 앱 설정으로
                if (!hasLocation() && !ActivityCompat.shouldShowRequestPermissionRationale(this, Manifest.permission.ACCESS_FINE_LOCATION)
                    && store.meta("asked_perm") == "1") {
                    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
                } else { store.setMeta("asked_perm", "1"); askPermissions() }
            }
            !getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName) ->
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
        }
    }

    private fun toast(s: String) = android.widget.Toast.makeText(this, s, android.widget.Toast.LENGTH_SHORT).show()
}
