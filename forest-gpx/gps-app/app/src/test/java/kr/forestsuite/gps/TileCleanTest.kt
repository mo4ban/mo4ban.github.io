package kr.forestsuite.gps

import org.junit.Assert.assertEquals
import org.junit.Test

class TileCleanTest {
    private fun argb(a: Int, r: Int, g: Int, b: Int) = (a shl 24) or (r shl 16) or (g shl 8) or b

    @Test
    fun removesFillKeepsLinesAndText() {
        val fill = argb(255, 250, 240, 200)        // 필지 바탕 (넓게)
        val line = argb(255, 230, 30, 30)          // 경계선
        val text = argb(255, 0, 0, 0)              // 지번 글자
        val semi = argb(120, 100, 200, 100)        // 반투명 바탕
        val px = IntArray(100) { fill }
        px[0] = line; px[1] = text; px[2] = semi; px[3] = argb(255, 255, 245, 205); px[4] = 0
        TileClean.stripPixels(px)
        assertEquals(line, px[0])
        assertEquals(text, px[1])
        assertEquals(0, px[2])
        assertEquals(0, px[3])   // 바탕과 비슷한 색도 지움
        assertEquals(0, px[50])
    }

    @Test
    fun keepsAllWhenNoWideFill() {
        val px = IntArray(10) { argb(255, it * 20, 0, 0) }
        val before = px.copyOf()
        TileClean.stripPixels(px)
        assertEquals(before.toList(), px.toList())
    }
}
