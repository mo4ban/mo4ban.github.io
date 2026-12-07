package kr.forestsuite.gps

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sqrt

class InsideTest {
    // 약 200m × 200m 네모
    private val sq = listOf(38.0 to 127.0, 38.0 to 127.002277, 38.0018 to 127.002277, 38.0018 to 127.0, 38.0 to 127.0)

    @Test fun squareCenter() {
        val s = Inside.spot(sq)
        assertNotNull(s)
        assertEquals(38.0009, s!!.lat, 0.0001)
        assertEquals(127.00114, s.lon, 0.0001)
        assertEquals(100.0, s.radiusM, 8.0)
    }

    @Test fun lShapeSpotIsInsideNotBoxCenter() {
        // ㄱ자: 네모 상자 가운데는 구역 밖
        val l = listOf(38.0 to 127.0, 38.0 to 127.003, 38.0005 to 127.003, 38.0005 to 127.0006,
            38.003 to 127.0006, 38.003 to 127.0, 38.0 to 127.0)
        val s = Inside.spot(l)!!
        val inArmA = s.lat < 38.0005 && s.lon in 127.0..127.003
        val inArmB = s.lon < 127.0006 && s.lat in 38.0..38.003
        assertTrue(inArmA || inArmB)
        assertTrue(s.radiusM in 25.0..35.0)  // 팔 너비 약 53~55m, 안쪽 모서리 근처가 가장 넓어 약 31.6m
    }

    @Test fun fitSizeKeepsBoxInCircle() {
        val ts = Inside.fitSize(50.0, 4.0, 1)
        val w = (4.0 + 0.7) * ts
        val h = (1.25 + 0.7) * ts
        assertEquals(50.0, sqrt(w * w + h * h) / 2, 0.001)
    }
}
