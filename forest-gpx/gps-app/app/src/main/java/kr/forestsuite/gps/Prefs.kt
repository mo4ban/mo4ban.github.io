package kr.forestsuite.gps

import android.content.Context

/** 서버 주소·기기 토큰·이름·배정 사업 (이 폰 안에만, 백업 제외) */
class Prefs(ctx: Context) {
    private val p = ctx.getSharedPreferences("gps", Context.MODE_PRIVATE)

    var server: String
        get() = p.getString("server", "") ?: ""
        set(v) = p.edit().putString("server", v).apply()
    var token: String
        get() = p.getString("token", "") ?: ""
        set(v) = p.edit().putString("token", v).apply()
    var workerName: String
        get() = p.getString("name", "") ?: ""
        set(v) = p.edit().putString("name", v).apply()
    /** 서버가 등록을 끊었음 (새 등록코드 필요) */
    var revoked: Boolean
        get() = p.getBoolean("revoked", false)
        set(v) = p.edit().putBoolean("revoked", v).apply()
    /** 마지막으로 받은 배정 사업 JSON 배열 (통신 안 돼도 작업 시작할 수 있게) */
    var projectsJson: String
        get() = p.getString("projects", "[]") ?: "[]"
        set(v) = p.edit().putString("projects", v).apply()
    var lastProject: String
        get() = p.getString("last_project", "") ?: ""
        set(v) = p.edit().putString("last_project", v).apply()
    /** 저장 간격(초): 1·3·5·10 */
    var intervalSec: Int
        get() = p.getInt("interval", 5)
        set(v) = p.edit().putInt("interval", v).apply()

    /** 지도: 지번·리 경계 켜기 */
    var mapCad: Boolean
        get() = p.getBoolean("map_cad", true)
        set(v) = p.edit().putBoolean("map_cad", v).apply()
    var mapRi: Boolean
        get() = p.getBoolean("map_ri", true)
        set(v) = p.edit().putBoolean("map_ri", v).apply()
    /** 지도: 사업별 마지막으로 받은 작업구역 (산속에서 통신이 안 돼도 보이게) */
    fun zonesCache(pid: String): String = p.getString("zones_$pid", "") ?: ""
    fun setZonesCache(pid: String, json: String) = p.edit().putString("zones_$pid", json).apply()

    /** 도면 겹쳐 보기: 켜 둔 도면 id (사업 상관없이) · 사업별 마지막으로 받은 도면 목록 */
    var drawOn: Set<Int>
        get() = (p.getStringSet("draw_on", emptySet()) ?: emptySet()).mapNotNull { it.toIntOrNull() }.toSet()
        set(v) = p.edit().putStringSet("draw_on", v.map { it.toString() }.toSet()).apply()
    fun drawingsCache(pid: String): String = p.getString("draws_$pid", "") ?: ""
    fun setDrawingsCache(pid: String, json: String) = p.edit().putString("draws_$pid", json).apply()

    val enrolled get() = token.isNotEmpty() && !revoked

    companion object {
        const val AUTO_STOP_MS = 10L * 3600 * 1000      // 10시간 지나면 자동 종료 (사용자 결정)
        const val AUTO_STOP_WARN_MS = AUTO_STOP_MS - 30L * 60 * 1000  // 30분 전 알림
        const val SYNC_EVERY_MS = 30L * 60 * 1000       // 30분마다 묶음 전송
        const val MAX_BATCH = 2000
    }
}
