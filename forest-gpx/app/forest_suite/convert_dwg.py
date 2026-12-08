"""DWG → DXF 변환.

우선순위
1. ODA File Converter (윈도우 배포판 기본, 가장 안정적)
2. LibreDWG WebAssembly (`@mlightcad/libredwg-web`, Node.js 필요) — 설치 없이 쓰는 대안
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NODE_SCRIPT = HERE / "dwg2dxf.mjs"
# exe(PyInstaller)로 묶었을 때 함께 넣은 파일이 풀리는 곳
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE.parent))


class ConvertError(RuntimeError):
    pass


def _find_oda() -> str | None:
    env = os.environ.get("ODA_CONVERTER")
    if env and Path(env).exists():
        return env
    for name in ("ODAFileConverter", "ODAFileConverter.exe"):
        p = shutil.which(name)
        if p:
            return p
    for base in (r"C:\Program Files\ODA",):
        if Path(base).exists():
            for exe in Path(base).glob("**/ODAFileConverter.exe"):
                return str(exe)
    return None


def _libredwg_dir() -> Path | None:
    env = os.environ.get("LIBREDWG_WEB_DIR")  # node_modules 가 있는 폴더
    cands = [Path(env)] if env else []
    cands += [BUNDLE, HERE.parent, Path.cwd()]
    for c in cands:
        if (c / "node_modules/@mlightcad/libredwg-web/wasm/libredwg-web.js").exists():
            return c
    return None


def convert(dwg: Path, out_dir: Path) -> tuple[Path, str]:
    """DWG 를 DXF 로 바꾸고 (DXF 경로, 사용한 변환기 이름)을 돌려준다. 원본은 건드리지 않는다."""
    dwg = Path(dwg)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (dwg.stem + ".dxf")

    oda = _find_oda()
    if oda:
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dst:
            shutil.copy2(dwg, Path(src) / dwg.name)
            # 입력폴더 출력폴더 버전 형식 재귀 감사
            subprocess.run([oda, src, dst, "ACAD2018", "DXF", "0", "1", "*.DWG"],
                           check=True, capture_output=True, timeout=600)
            got = next(Path(dst).glob("*.dxf"), None)
            if not got:
                raise ConvertError("ODA File Converter 가 DXF 를 만들지 못했습니다.")
            shutil.move(str(got), out)
        return out, "ODA File Converter"

    lib = _libredwg_dir()
    bundled = BUNDLE / "node" / ("node.exe" if os.name == "nt" else "node")
    node = str(bundled) if bundled.exists() else shutil.which("node")
    if lib and node:
        flags = {"creationflags": 0x08000000} if os.name == "nt" else {}  # 윈도우에서 검은 창 숨김
        r = subprocess.run([node, "--max-old-space-size=6000", str(NODE_SCRIPT), str(dwg), str(out)],
                           capture_output=True, text=True, timeout=900,
                           env={**os.environ, "LIBREDWG_WEB_DIR": str(lib)}, **flags)
        if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            raise ConvertError(f"LibreDWG 변환 실패: {r.stderr.strip()[-400:]}")
        return out, "LibreDWG"

    raise ConvertError("DWG 변환기를 찾지 못했습니다. ODA File Converter 를 설치하거나, "
                       "app 폴더에서 `npm install` 로 LibreDWG 를 설치하세요.")
