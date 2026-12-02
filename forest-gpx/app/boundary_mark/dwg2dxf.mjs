// LibreDWG(WebAssembly)로 DWG 를 DXF 로 변환한다.
// 사용: node dwg2dxf.mjs 입력.dwg 출력.dxf   (LIBREDWG_WEB_DIR = node_modules 가 있는 폴더)
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const base = path.join(process.env.LIBREDWG_WEB_DIR || '.', 'node_modules/@mlightcad/libredwg-web/wasm');
const mod = await import(pathToFileURL(path.join(base, 'libredwg-web.js')).href);
const createModule = mod.createModule || mod.default;
const m = await createModule({ locateFile: (f) => path.join(base, f) });

const [inp, out] = process.argv.slice(2);
if (!inp || !out) { console.error('usage: node dwg2dxf.mjs in.dwg out.dxf'); process.exit(2); }
m.FS.writeFile('/in.dwg', new Uint8Array(fs.readFileSync(inp)));
const rc = m.dwg_write_dxf('/in.dwg', '/out.dxf');
let data;
try { data = m.FS.readFile('/out.dxf'); } catch { console.error(`no output (rc=${rc})`); process.exit(1); }
fs.writeFileSync(out, data);
console.log(JSON.stringify({ rc, bytes: data.length }));
