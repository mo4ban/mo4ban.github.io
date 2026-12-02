"""명령줄 실행.

  python -m boundary_mark scan 도면.dwg|dxf          # 경계 후보 레이어 보기
  python -m boundary_mark run  도면.dwg|dxf --name "사업명" --layer "경계 레이어" [...]
  python -m boundary_mark batch 작업목록.json        # 여러 도면 한 번에
  python -m boundary_mark vworld-test                # 브이월드 키·연결 점검
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .areas import ha_trunc


def _scan(path: str, top: int) -> None:
    from .convert_dwg import convert
    from .extract import read_drawing
    p = Path(path)
    if p.suffix.lower() == ".dwg":
        p, how = convert(p, p.parent / "_work")
        print(f"변환: {how}")
    drw = read_drawing(str(p))
    print(f"DXF {drw.dxfversion}, 레이어 {len(drw.layers)}개")
    print(f"{'점수':>4} {'폐합':>5} {'면적합계':>10}  {'Y중앙값':>10}  레이어")
    for li in drw.candidates()[:top]:
        tot = sum(r.area for r in li.rings if r.area <= 1000e4)
        y = f"{li.median_y:,.0f}" if li.median_y else "-"
        print(f"{li.score:>4} {len(li.rings):>5} {str(ha_trunc(tot)) + 'ha':>10}  {y:>10}  {li.name}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="boundary_mark")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan"); s.add_argument("path"); s.add_argument("--top", type=int, default=20)
    r = sub.add_parser("run"); r.add_argument("path")
    r.add_argument("--name", required=True); r.add_argument("--layer", action="append", required=True)
    r.add_argument("--out", default="out"); r.add_argument("--cadastre", action="append", default=[])
    r.add_argument("--jibun-text", action="append", default=[]); r.add_argument("--design", action="append", default=[])
    r.add_argument("--max-ha", type=float, default=1000); r.add_argument("--epsg", type=int)
    r.add_argument("--no-vworld", action="store_true")
    b = sub.add_parser("batch"); b.add_argument("jobs")
    v = sub.add_parser("vworld-test"); v.add_argument("--lon", type=float, default=127.0)
    v.add_argument("--lat", type=float, default=37.5)
    a = ap.parse_args(argv)

    if a.cmd == "vworld-test":
        from .vworld import self_test, VWorldError
        try:
            print(self_test(a.lon, a.lat))
            return 0
        except VWorldError as e:
            print(e)
            return 1
    if a.cmd == "scan":
        _scan(a.path, a.top)
        return 0
    from .pipeline import Job, run
    if a.cmd == "run":
        jobs = [Job(a.path, a.name, a.layer, a.out, a.cadastre, a.jibun_text, a.design, None, a.max_ha,
                    None, a.epsg, not a.no_vworld)]
    else:
        spec = json.loads(Path(a.jobs).read_text(encoding="utf-8"))
        base = Path(a.jobs).parent
        jobs = []
        for j in spec["jobs"]:
            j = dict(j)
            j["source"] = str((base / j["source"]).resolve())
            j["out_dir"] = str((base / j.get("out_dir", spec.get("out_dir", "out"))).resolve())
            jobs.append(Job(**j))
    code = 0
    for job in jobs:
        rep = run(job)
        print(f"[{rep.get('결과')}] {job.project}: {rep.get('경계', {}).get('사업면적', '-')}, "
              f"{rep.get('좌표계', {}).get('판정', '-')}, GPX={rep.get('GPX', '-')}")
        for w in rep.get("경고", []):
            print("   확인:", w)
        if rep.get("결과") != "완료":
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
