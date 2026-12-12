package kr.forestsuite.gps

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.zip.GZIPOutputStream

class ApiError(val code: Int, msg: String) : IOException(msg)

/** NAS 산림사업 서버 (HTTPS). 실패는 ApiError(서버 응답) 또는 IOException(통신 안 됨) */
object Api {
    private fun call(base: String, method: String, path: String, token: String?, body: JSONObject?, gzip: Boolean = false): JSONObject {
        val c = URL(base + path).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 15000
            c.readTimeout = 30000
            c.setRequestProperty("Accept", "application/json")
            if (token != null) c.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                var data = body.toString().toByteArray(Charsets.UTF_8)
                if (gzip) {
                    val bo = ByteArrayOutputStream()
                    GZIPOutputStream(bo).use { it.write(data) }
                    data = bo.toByteArray()
                    c.setRequestProperty("Content-Encoding", "gzip")
                }
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setFixedLengthStreamingMode(data.size)
                c.outputStream.use { it.write(data) }
            }
            val code = c.responseCode
            val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            if (code >= 400) {
                val msg = try { JSONObject(text).optString("detail", "") } catch (e: Exception) { "" }
                throw ApiError(code, msg.ifEmpty { "서버 응답 $code" })
            }
            return if (text.isBlank()) JSONObject() else JSONObject(text)
        } finally {
            c.disconnect()
        }
    }

    fun enroll(base: String, phone: String, code: String, model: String, ver: String): JSONObject =
        call(base, "POST", "/api/w/enroll", null, JSONObject().put("phone", phone).put("code", code)
            .put("model", model.take(80)).put("app_version", ver))

    fun me(base: String, token: String): JSONObject = call(base, "GET", "/api/w/me", token, null)

    /** 지도: 이 사업에서 내 작업구역 (관리자가 고른 것만) + 지번 지도 열쇠 */
    fun zones(base: String, token: String, projectId: String): JSONObject =
        call(base, "GET", "/api/w/zones?project_id=" + java.net.URLEncoder.encode(projectId, "UTF-8"), token, null)

    /** 지도: 보이는 범위의 리 경계 (서,남,동,북) */
    fun ri(base: String, token: String, w: Double, s: Double, e: Double, n: Double): JSONObject =
        call(base, "GET", "/api/w/ri?bbox=%.4f,%.4f,%.4f,%.4f".format(java.util.Locale.US, w, s, e, n), token, null)

    /** 도면 겹쳐 보기: 이 사업에서 내가 볼 수 있는 도면 */
    fun drawings(base: String, token: String, projectId: String): JSONObject =
        call(base, "GET", "/api/w/drawings?project_id=" + java.net.URLEncoder.encode(projectId, "UTF-8"), token, null)

    /** 선·글자 도면 (GeoJSON + legend + styles) */
    fun drawingVector(base: String, token: String, id: Int): JSONObject =
        call(base, "GET", "/api/w/drawings/$id/vector", token, null)

    fun batch(base: String, token: String, body: JSONObject): JSONObject = call(base, "POST", "/api/w/batch", token, body, gzip = true)
}
