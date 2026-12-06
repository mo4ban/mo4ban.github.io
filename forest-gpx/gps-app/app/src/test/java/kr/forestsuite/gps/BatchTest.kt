package kr.forestsuite.gps

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BatchTest {
    private val s = Session("abcd-1234-efgh", "p1", "사업", 1000L, null, "", 2, 2000L, 5f)
    private val pts = listOf(
        Pt(0, 1000L, 37.5, 127.0, 4.5f, 100.0, 1.2f, 90f, "fused"),
        Pt(1, 2000L, 37.6, 127.1, null, null, null, null, "fused"),
    )

    @Test fun batchJson() {
        val j = Batch.json(s, pts, "0.1.0", Batch.id(s.uuid, 0, 1))
        assertEquals("abcd-1234-efgh-0-1", j.getString("batch_uuid"))
        val ses = j.getJSONObject("session")
        assertEquals("p1", ses.getString("project_id"))
        assertFalse(ses.has("ended_at"))
        val a = j.getJSONArray("points")
        assertEquals(2, a.length())
        assertEquals(4.5, a.getJSONObject(0).getDouble("acc"), 1e-6)
        assertFalse(a.getJSONObject(1).has("acc"))
    }

    @Test fun endOnly() {
        val e = s.copy(endedAt = 5000L, endReason = "작업 종료")
        val j = Batch.json(e, emptyList(), "0.1.0", Batch.endId(e.uuid))
        assertEquals(5000L, j.getJSONObject("session").getLong("ended_at"))
        assertTrue(j.getString("batch_uuid").endsWith("-end"))
    }

    @Test fun server() {
        assertEquals("https://nas.myds.me:5444", Batch.normalizeServer(" nas.myds.me:5444/ "))
        assertEquals("https://a.b:5444", Batch.normalizeServer("https://a.b:5444/api/health"))
        assertEquals("01012345678", Batch.digits("010-1234-5678"))
    }
}
