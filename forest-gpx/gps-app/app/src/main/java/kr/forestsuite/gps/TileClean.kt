package kr.forestsuite.gps

import android.graphics.Bitmap

/** 브이월드 지적도는 필지마다 반투명 바탕색을 칠해 위성사진이 뿌옇게 된다 → 바탕을 지우고 선·지번만 (PC 프로그램과 같은 방법) */
object TileClean {
    fun strip(bmp: Bitmap): Bitmap {
        val b = if (bmp.isMutable) bmp else bmp.copy(Bitmap.Config.ARGB_8888, true)
        val px = IntArray(b.width * b.height)
        b.getPixels(px, 0, b.width, 0, 0, b.width, b.height)
        stripPixels(px)
        b.setPixels(px, 0, b.width, 0, 0, b.width, b.height)
        return b
    }

    /** ARGB 화소: 반투명(알파 200 미만)은 지우고, 가장 넓게 칠한 색(15% 이상)과 ±12 안인 것도 지움 */
    fun stripPixels(px: IntArray) {
        val cnt = HashMap<Int, Int>()
        for (c in px) if (c ushr 24 != 0) cnt[c] = (cnt[c] ?: 0) + 1
        val top = cnt.maxByOrNull { it.value }
        val fill = if (top != null && top.value >= px.size * 0.15) top.key else null
        for (i in px.indices) {
            val c = px[i]
            val a = c ushr 24
            if (a == 0) continue
            if (a < 200 || (fill != null && near(c, fill))) px[i] = 0
        }
    }

    private fun near(c: Int, f: Int): Boolean {
        for (s in intArrayOf(0, 8, 16, 24)) {
            if (Math.abs(((c shr s) and 255) - ((f shr s) and 255)) > 12) return false
        }
        return true
    }
}
