package kr.forestsuite.gps

import org.json.JSONArray
import org.json.JSONObject

/** 서버로 보내는 묶음 JSON (안드로이드 없이 시험할 수 있게 따로) */
object Batch {
    /** 같은 좌표 묶음은 항상 같은 번호 → 응답을 못 받아 다시 보내도 서버가 한 번만 저장 */
    fun id(sessionUuid: String, first: Int, last: Int) = "$sessionUuid-$first-$last"
    fun endId(sessionUuid: String) = "$sessionUuid-end"

    fun json(s: Session, pts: List<Pt>, appVersion: String, batchId: String): JSONObject {
        val sess = JSONObject()
            .put("uuid", s.uuid).put("project_id", s.projectId ?: JSONObject.NULL)
            .put("started_at", s.startedAt).put("app_version", appVersion)
        if (s.endedAt != null && pts.isEmpty()) sess.put("ended_at", s.endedAt).put("end_reason", s.endReason)
        val arr = JSONArray()
        for (p in pts) {
            val o = JSONObject().put("seq", p.seq).put("t", p.t).put("lat", p.lat).put("lon", p.lon).put("prov", p.prov)
            p.acc?.let { o.put("acc", it.toDouble()) }
            p.alt?.let { o.put("alt", it) }
            p.spd?.let { o.put("spd", it.toDouble()) }
            p.brg?.let { o.put("brg", it.toDouble()) }
            arr.put(o)
        }
        return JSONObject().put("batch_uuid", batchId).put("session", sess).put("points", arr)
    }

    /** 서버 주소 정리: 'nas.myds.me:5444/' → 'https://nas.myds.me:5444' */
    fun normalizeServer(u: String): String {
        var s = u.trim().trimEnd('/')
        if (s.isEmpty()) return s
        if (!s.startsWith("http://") && !s.startsWith("https://")) s = "https://$s"
        return s.replace(Regex("/(api|m|admin)(/.*)?$"), "")
    }

    fun digits(s: String) = s.filter { it.isDigit() }
}
