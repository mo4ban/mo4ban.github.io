"""exe 진입점: 프로그램 창을 연다 (브라우저를 따로 열지 않음).
FOREST_HEADLESS=1 (예전 BOUNDARY_MARK_HEADLESS) 이면 창 없이 내부 서버만 띄운다 (빌드 점검용)."""
import os
import sys
import traceback
from pathlib import Path

if __name__ == "__main__":
    # 콘솔 창이 없는 프로그램이라 출력 통로가 없다 → 버리는 곳으로
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    try:
        from boundary_mark.desktop import run
        run(headless="1" in (os.environ.get("FOREST_HEADLESS"), os.environ.get("BOUNDARY_MARK_HEADLESS")))
    except SystemExit:
        raise
    except Exception:
        try:
            from boundary_mark.paths import CONF
        except Exception:
            CONF = Path.home() / ".산림사업 통합"
        log = CONF / "오류기록.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        from boundary_mark.desktop import message
        message(f"실행 중 오류가 났습니다.\n자세한 내용: {log}")
        sys.exit(1)
