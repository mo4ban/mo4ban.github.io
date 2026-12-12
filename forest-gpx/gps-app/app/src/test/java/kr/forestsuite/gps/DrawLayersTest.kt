package kr.forestsuite.gps

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DrawLayersTest {
    @Test
    fun parsesDrawingsAndLegend() {
        val j = JSONObject(
            """{"drawings":[{"id":3,"name":"작업지시도","mode":"tiles","version":2,"bounds":[127.1,38.1,127.2,38.2],
               "legend":[{"name":"경계","color":"#FFD60A","width":"bold"},{"name":"지적선","color":"","width":"thin"}]}]}"""
        )
        val d = parseDrawings(j)
        assertEquals(1, d.size)
        assertEquals(3, d[0].id)
        assertEquals("tiles", d[0].mode)
        assertEquals(2, d[0].version)
        assertEquals(0xFFFFD60A.toInt(), d[0].legend[0].color)
        assertEquals(3.5f, d[0].legend[0].widthPx)
        assertEquals(1f, d[0].legend[1].widthPx)
        assertEquals(0xFFFFFFFF.toInt(), d[0].legend[1].color)  // 색이 없으면 흰색
    }

    @Test
    fun emptyList() {
        assertTrue(parseDrawings(JSONObject("{}")).isEmpty())
        assertTrue(parseDrawings(JSONObject("""{"drawings":[]}""")).isEmpty())
    }

    @Test
    fun tileUrl() {
        assertEquals(
            "https://nas.example:8443/api/w/drawings/3/t/18/223456/101234.png?k=abc&v=2",
            drawTileUrl("https://nas.example:8443/", 3, 2, "abc", 18, 223456, 101234)
        )
    }

    @Test
    fun hexColor() {
        assertEquals(0xFF0A84FF.toInt(), hexColor("#0A84FF"))
        assertEquals(0xFFFFFFFF.toInt(), hexColor("이상함"))
    }
}
