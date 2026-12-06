package kr.forestsuite.gps

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.location.Location
import java.util.UUID

data class Session(
    val uuid: String, val projectId: String?, val projectName: String, val startedAt: Long,
    val endedAt: Long?, val endReason: String, val points: Int, val lastT: Long?, val lastAcc: Float?,
)

data class Pt(
    val seq: Int, val t: Long, val lat: Double, val lon: Double, val acc: Float?, val alt: Double?,
    val spd: Float?, val brg: Float?, val prov: String,
)

/** 폰 안 기록 저장소 (SQLite, WAL). 좌표는 전송 확인(ACK) 뒤에만 sent=1 */
class Store private constructor(ctx: Context) : SQLiteOpenHelper(ctx, "track.db", null, 1) {

    override fun onConfigure(db: SQLiteDatabase) {
        db.enableWriteAheadLogging()
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE session (uuid TEXT PRIMARY KEY, project_id TEXT, project_name TEXT NOT NULL DEFAULT '',
               started_at INTEGER NOT NULL, ended_at INTEGER, end_reason TEXT NOT NULL DEFAULT '',
               next_seq INTEGER NOT NULL DEFAULT 0, points INTEGER NOT NULL DEFAULT 0, last_t INTEGER, last_acc REAL,
               end_sent INTEGER NOT NULL DEFAULT 0)"""
        )
        db.execSQL(
            """CREATE TABLE point (session_uuid TEXT NOT NULL, seq INTEGER NOT NULL, t INTEGER NOT NULL,
               lat REAL NOT NULL, lon REAL NOT NULL, acc REAL, alt REAL, spd REAL, brg REAL, prov TEXT,
               sent INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(session_uuid, seq))"""
        )
        db.execSQL("CREATE INDEX point_unsent ON point(sent, session_uuid, seq)")
        db.execSQL("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
    }

    override fun onUpgrade(db: SQLiteDatabase, o: Int, n: Int) {}

    private fun session(c: android.database.Cursor) = Session(
        c.getString(0), c.getString(1), c.getString(2) ?: "", c.getLong(3),
        if (c.isNull(4)) null else c.getLong(4), c.getString(5) ?: "", c.getInt(6),
        if (c.isNull(7)) null else c.getLong(7), if (c.isNull(8)) null else c.getFloat(8),
    )

    private val cols = "uuid, project_id, project_name, started_at, ended_at, end_reason, points, last_t, last_acc"

    /** 끝나지 않은 세션 (작업 중) */
    fun openSession(): Session? = readableDatabase.rawQuery(
        "SELECT $cols FROM session WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1", null
    ).use { if (it.moveToFirst()) session(it) else null }

    fun sessionsSince(t: Long): List<Session> = readableDatabase.rawQuery(
        "SELECT $cols FROM session WHERE COALESCE(last_t, started_at) >= ? ORDER BY started_at", arrayOf(t.toString())
    ).use { c -> buildList { while (c.moveToNext()) add(session(c)) } }

    fun startSession(projectId: String?, projectName: String, now: Long): String {
        val id = UUID.randomUUID().toString()
        writableDatabase.insertOrThrow("session", null, ContentValues().apply {
            put("uuid", id); put("project_id", projectId); put("project_name", projectName); put("started_at", now)
        })
        return id
    }

    /** 좌표 하나 저장 (짧은 트랜잭션: 번호 매기기 + 넣기 + 세션 요약) */
    fun addPoint(sid: String, l: Location) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val seq = db.rawQuery("SELECT next_seq FROM session WHERE uuid=? AND ended_at IS NULL", arrayOf(sid))
                .use { if (it.moveToFirst()) it.getInt(0) else -1 }
            if (seq < 0) return
            db.insertOrThrow("point", null, ContentValues().apply {
                put("session_uuid", sid); put("seq", seq); put("t", l.time)
                put("lat", l.latitude); put("lon", l.longitude)
                if (l.hasAccuracy()) put("acc", l.accuracy)
                if (l.hasAltitude()) put("alt", l.altitude)
                if (l.hasSpeed()) put("spd", l.speed)
                if (l.hasBearing()) put("brg", l.bearing)
                put("prov", l.provider ?: "")
            })
            db.execSQL(
                "UPDATE session SET next_seq=?, points=points+1, last_t=?, last_acc=? WHERE uuid=?",
                arrayOf<Any?>(seq + 1, l.time, if (l.hasAccuracy()) l.accuracy else null, sid)
            )
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun endSession(sid: String, at: Long, reason: String) {
        writableDatabase.execSQL(
            "UPDATE session SET ended_at=?, end_reason=? WHERE uuid=? AND ended_at IS NULL", arrayOf<Any>(at, reason, sid)
        )
    }

    fun unsentCount(): Int = readableDatabase.rawQuery("SELECT COUNT(*) FROM point WHERE sent=0", null)
        .use { it.moveToFirst(); it.getInt(0) }

    /** 보낼 것: 가장 오래된 세션의 안 보낸 좌표 (최대 limit 개) */
    fun nextChunk(limit: Int): Pair<Session, List<Pt>>? {
        val sid = readableDatabase.rawQuery(
            "SELECT p.session_uuid FROM point p JOIN session s ON s.uuid=p.session_uuid WHERE p.sent=0 " +
                "ORDER BY s.started_at, p.seq LIMIT 1", null
        ).use { if (it.moveToFirst()) it.getString(0) else null } ?: return null
        val s = readableDatabase.rawQuery("SELECT $cols FROM session WHERE uuid=?", arrayOf(sid))
            .use { it.moveToFirst(); session(it) }
        val pts = readableDatabase.rawQuery(
            "SELECT seq,t,lat,lon,acc,alt,spd,brg,prov FROM point WHERE session_uuid=? AND sent=0 ORDER BY seq LIMIT ?",
            arrayOf(sid, limit.toString())
        ).use { c ->
            buildList {
                while (c.moveToNext()) add(
                    Pt(
                        c.getInt(0), c.getLong(1), c.getDouble(2), c.getDouble(3),
                        if (c.isNull(4)) null else c.getFloat(4), if (c.isNull(5)) null else c.getDouble(5),
                        if (c.isNull(6)) null else c.getFloat(6), if (c.isNull(7)) null else c.getFloat(7), c.getString(8) ?: "",
                    )
                )
            }
        }
        return s to pts
    }

    fun markSent(sid: String, firstSeq: Int, lastSeq: Int) {
        writableDatabase.execSQL(
            "UPDATE point SET sent=1 WHERE session_uuid=? AND seq BETWEEN ? AND ?", arrayOf<Any>(sid, firstSeq, lastSeq)
        )
    }

    /** 좌표는 다 보냈는데 '작업 종료'를 아직 못 알린 세션 */
    fun endsToSend(): List<Session> = readableDatabase.rawQuery(
        "SELECT $cols FROM session s WHERE ended_at IS NOT NULL AND end_sent=0 " +
            "AND NOT EXISTS (SELECT 1 FROM point p WHERE p.session_uuid=s.uuid AND p.sent=0)", null
    ).use { c -> buildList { while (c.moveToNext()) add(session(c)) } }

    fun markEndSent(sid: String) = writableDatabase.execSQL("UPDATE session SET end_sent=1 WHERE uuid=?", arrayOf(sid))

    /** 보낸 지 7일 지난 기록은 폰에서 지움 (서버에 있음) */
    fun purge(now: Long) {
        val old = now - 7L * 86400 * 1000
        val db = writableDatabase
        db.execSQL(
            "DELETE FROM point WHERE sent=1 AND session_uuid IN (SELECT uuid FROM session WHERE end_sent=1 AND ended_at<?)",
            arrayOf<Any>(old)
        )
        db.execSQL(
            "DELETE FROM session WHERE end_sent=1 AND ended_at<? AND NOT EXISTS (SELECT 1 FROM point p WHERE p.session_uuid=session.uuid)",
            arrayOf<Any>(old)
        )
    }

    fun meta(k: String): String? = readableDatabase.rawQuery("SELECT v FROM meta WHERE k=?", arrayOf(k))
        .use { if (it.moveToFirst()) it.getString(0) else null }

    fun setMeta(k: String, v: String) = writableDatabase.execSQL(
        "INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", arrayOf(k, v)
    )

    companion object {
        @Volatile private var inst: Store? = null
        fun get(ctx: Context): Store = inst ?: synchronized(this) { inst ?: Store(ctx.applicationContext).also { inst = it } }
    }
}
