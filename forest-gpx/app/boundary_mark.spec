# PyInstaller 설정: pyinstaller boundary_mark.spec
# 결과: dist/산림사업통합/산림사업통합.exe (콘솔 창 없는 윈도우 프로그램) → packaging/installer.iss 로 설치 파일
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = [("web", "web"), ("boundary_mark/dwg2dxf.mjs", "boundary_mark"), ("boundary_mark/regions.json", "boundary_mark")]
datas += [("node_modules/@mlightcad/libredwg-web/wasm", "node_modules/@mlightcad/libredwg-web/wasm"),
          ("node_modules/@mlightcad/libredwg-web/package.json", "node_modules/@mlightcad/libredwg-web")]
if os.path.isdir("node"):  # 빌드 때 받아둔 node 실행 파일
    datas += [("node", "node")]
datas += collect_data_files("pyproj") + collect_data_files("ezdxf") + collect_data_files("matplotlib")

a = Analysis(["run_app.py"], pathex=["."], datas=datas,
             hiddenimports=collect_submodules("uvicorn") + ["multipart", "python_multipart", "shapefile", "contourpy", "pypdf", "olefile"],
             excludes=["tkinter", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="산림사업통합", console=False,
          icon="packaging/icon.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="산림사업통합")
