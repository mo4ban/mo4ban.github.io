// 현장관리: 근로자(등록코드) · 배정 · 동선 보기 — NAS 산림사업 서버의 근로자 GPS 기록
(function () {
  'use strict';
  const $ = (s, el) => (el || document).querySelector(s);
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s == null ? '' : String(s));
  const GAP_MS = 5 * 60 * 1000;          // 5분 넘게 비면 선을 끊음 (서버 GPX 와 같은 기준)
  const LATE_MS = 45 * 60 * 1000;        // 기록 중인데 45분 넘게 못 받으면 '갱신 지연' (30분 묶음 + 여유)
  const COLORS = ['#E8B931', '#4FB3E8', '#F07B55', '#9B7BE0', '#4CC38A', '#E86FB0', '#C9D04A', '#5C8DF0'];
  const TABS = [['workers', '근로자'], ['assign', '배정'], ['track', '동선 보기'], ['accounts', '계정']];
  const ST = { conn: null, tab: 'track', workers: [], projects: [], day: '', pid: '', wid: '', only: null,
    sessions: [], pts: {}, map: null, layer: null, timer: null, q: '', apid: '', cad: false, ri: false, bnd: true, bcache: {}, bkey: null, bleg: '' };
  try {
    ST.tab = localStorage.getItem('fx.siteTab') || 'track'; ST.pid = localStorage.getItem('fx.sitePid') || '';
    ST.cad = !!localStorage.getItem('fx.siteCad'); ST.ri = !!localStorage.getItem('fx.siteRi'); ST.bnd = localStorage.getItem('fx.siteBnd') !== '0';
  } catch (e) { /* 무시 */ }

  const today = () => { const d = new Date(Date.now() + 9 * 3600e3); return d.toISOString().slice(0, 10); };  // 한국 날짜
  const hm = (ms) => ms ? new Date(ms).toTimeString().slice(0, 5) : '';
  const ago = (ms) => { const m = Math.round((Date.now() - ms) / 60000); return m < 1 ? '방금' : m < 60 ? m + '분 전' : m < 1440 ? Math.floor(m / 60) + '시간 ' + (m % 60) + '분 전' : Math.floor(m / 1440) + '일 전'; };
  const phone = (p) => (p || '').replace(/^(\d{3})(\d{3,4})(\d{4})$/, '$1-$2-$3');
  const root = () => $('#stMain');
  const json = (method, data) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data || {}) });
  async function call(path, opts) {
    const fn = window.FXBiz && window.FXBiz.call;
    return fn(path, opts);
  }
  function onErr(e) {
    if (e.status === 401 || /로그인/.test(e.message)) { ST.conn = null; renderNoConn(e.message); } else fx().toast(e.message);
  }

  async function open() {
    stopTimer();
    try { ST.conn = await call('/api/biz/status'); } catch (e) { ST.conn = { logged_in: false }; }
    if (!ST.conn.logged_in) return renderNoConn();
    renderShell();
    try {
      const [ws, ps] = await Promise.all([call('/api/site/workers'), call('/api/biz/projects')]);
      ST.workers = ws; ST.projects = (ps.items || []).filter((p) => p.status !== '준공' || p.year >= new Date().getFullYear() - 1);
    } catch (e) { return onErr(e); }
    if (!ST.projects.some((p) => p.id === ST.pid)) ST.pid = '';
    tab(ST.tab);
  }

  function renderNoConn(msg) {
    root().innerHTML = '<div class="bz-login"><h1>현장관리</h1><p class="facts">근로자 GPS 기록은 회사 NAS 의 <b>산림사업 서버</b>(0.2 이상)에 모입니다. ' +
      '먼저 <b>사업</b> 메뉴에서 서버에 연결하세요.</p><p><a class="primary narrow" href="#/biz" style="display:inline-block;text-decoration:none;padding:10px 16px">사업 메뉴에서 연결</a></p>' +
      '<p class="also" role="status">' + esc(msg || '') + '</p></div>';
  }

  function renderShell() {
    root().innerHTML = '<div class="st"><nav class="st-side" aria-label="현장관리">' +
      TABS.map(([k, n]) => '<button type="button" data-tab="' + k + '">' + n + '</button>').join('') +
      '<a class="st-side-link" href="#/biz">사업 목록 ↗</a>' +
      '<p class="st-conn">산림사업 서버 <b>연결됨</b><br>' + esc((ST.conn.url || '').replace(/^https?:\/\//, '')) +
      (ST.conn.server_version ? ' · v' + esc(ST.conn.server_version) : '') + '</p></nav><section class="st-body" id="stBody"></section></div>';
    root().querySelectorAll('[data-tab]').forEach((b) => b.addEventListener('click', () => tab(b.dataset.tab)));
  }

  function tab(k) {
    stopTimer();
    ST.tab = k; try { localStorage.setItem('fx.siteTab', k); } catch (e) { /* 무시 */ }
    root().querySelectorAll('[data-tab]').forEach((b) => b.setAttribute('aria-current', b.dataset.tab === k ? 'page' : 'false'));
    playStop(); PL.on = false; PL.lay = null;
    ST.map = null; ST.blayer = null; ST.bcache = {};
    ({ workers: renderWorkers, assign: renderAssign, track: renderTrack, accounts: renderAccounts })[k]();
  }
  async function reloadWorkers() { ST.workers = await call('/api/site/workers'); }

  // ========================= 근로자 =========================
  function wState(w) {
    if (!w.active) return '<span class="st-chip off">사용 중지</span>';
    if (w.devices) return '<span class="st-chip ok">등록됨</span> ' + esc(w.device_model || '');
    if (w.code_expires) return '<span class="st-chip wait">코드 발급됨 (' + Math.max(1, Math.round((w.code_expires * 1000 - Date.now()) / 3600e3)) + '시간 남음)</span>';
    return '<span class="st-chip none">폰 등록 전</span>';
  }
  function renderWorkers() {
    const q = ST.q.trim(), qd = q.replace(/\D/g, '');
    const rows = ST.workers.filter((w) => !q || w.name.includes(q) || (qd && w.phone.includes(qd)));
    $('#stBody').innerHTML =
      '<div class="st-bar"><label class="st-f">검색<input type="search" id="stQ" placeholder="이름·번호" value="' + esc(ST.q) + '"></label>' +
      '<span class="facts">근로자 ' + ST.workers.filter((w) => w.active).length + '명</span>' +
      '<button class="primary narrow" type="button" id="stAdd">+ 근로자 추가</button></div>' +
      '<div class="st-tblwrap"><table class="st-tbl"><thead><tr><th>이름</th><th>휴대폰</th><th>폰 등록</th><th>배정 사업</th><th>마지막 연결</th><th></th></tr></thead><tbody>' +
      (rows.length ? rows.map((w) => '<tr class="' + (w.active ? '' : 'st-off') + '"><td><b>' + esc(w.name) + '</b>' + (w.memo ? '<div class="facts">' + esc(w.memo) + '</div>' : '') + '</td>' +
        '<td>' + esc(phone(w.phone)) + '</td><td>' + wState(w) + '</td>' +
        '<td>' + (w.projects.length ? w.projects.map((p) => esc(p.name)).join('<br>') : '<span class="facts">없음</span>') + '</td>' +
        '<td>' + (w.last_seen ? ago(w.last_seen * 1000) : '') + '</td>' +
        '<td class="st-acts">' + (w.active
          ? '<button class="ghost" data-code="' + w.id + '">' + (w.devices ? '새 등록코드' : '등록코드') + '</button>' +
            (w.devices ? '<button class="ghost" data-cut="' + w.id + '">폰 연결 끊기</button>' : '') +
            '<button class="ghost" data-edit="' + w.id + '">고치기</button>'
          : '<button class="ghost" data-on="' + w.id + '">다시 사용</button>') + '</td></tr>').join('')
        : '<tr><td colspan="6" class="st-empty">' + (q ? '찾는 근로자가 없습니다' : '근로자를 추가하면 등록코드가 나옵니다. 근로자는 폰 앱에 번호와 코드를 넣어 등록합니다.') + '</td></tr>') +
      '</tbody></table></div>' +
      '<p class="facts st-note">폰을 바꾸거나 잃어버리면 <b>폰 연결 끊기</b> → <b>새 등록코드</b>. 그만둔 사람은 <b>고치기 → 사용 중지</b> (기록은 남음).</p>';
    const qi = $('#stQ');
    qi.addEventListener('input', () => { ST.q = qi.value; const pos = qi.selectionStart; renderWorkers(); const n = $('#stQ'); n.focus(); n.setSelectionRange(pos, pos); });
    $('#stAdd').addEventListener('click', () => editWorker(null));
    $('#stBody').querySelectorAll('[data-code]').forEach((b) => b.addEventListener('click', () => issueCode(+b.dataset.code)));
    $('#stBody').querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => editWorker(ST.workers.find((w) => w.id === +b.dataset.edit))));
    $('#stBody').querySelectorAll('[data-cut]').forEach((b) => b.addEventListener('click', () => cutPhone(ST.workers.find((w) => w.id === +b.dataset.cut))));
    $('#stBody').querySelectorAll('[data-on]').forEach((b) => b.addEventListener('click', async () => {
      try { await call('/api/site/workers/' + b.dataset.on, json('PATCH', { active: true })); await reloadWorkers(); renderWorkers(); } catch (e) { onErr(e); }
    }));
  }

  function dialog(html) {
    const d = $('#stDialog');
    d.innerHTML = html; d.showModal();
    d.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => d.close()));
    return d;
  }

  function editWorker(w) {
    const d = dialog('<form method="dialog" id="stWF"><h2>' + (w ? '근로자 고치기' : '근로자 추가') + '</h2>' +
      '<p class="facts">' + (w ? '' : '추가하면 바로 등록코드가 나옵니다.') + '</p>' +
      '<label class="field">이름<input id="stWN" required maxlength="40" value="' + esc(w ? w.name : '') + '"></label>' +
      '<label class="field">휴대폰 번호<input id="stWP" required inputmode="tel" placeholder="010-0000-0000" value="' + esc(w ? phone(w.phone) : '') + '"></label>' +
      '<label class="field">메모 (선택)<input id="stWM" maxlength="500" value="' + esc(w ? w.memo : '') + '"></label>' +
      '<p class="also" id="stWMsg" role="status"></p>' +
      '<div class="st-dacts">' + (w ? '<button class="ghost st-danger" type="button" id="stWOff">사용 중지</button>' : '') +
      '<span style="flex:1"></span><button class="ghost" type="button" data-close>취소</button><button class="primary narrow" type="submit">' + (w ? '저장' : '추가하고 등록코드 받기') + '</button></div></form>');
    $('#stWF').addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = { name: $('#stWN').value.trim(), phone: $('#stWP').value, memo: $('#stWM').value };
      try {
        if (w) await call('/api/site/workers/' + w.id, json('PATCH', body));
        else { const r = await call('/api/site/workers', json('POST', body)); d.close(); await reloadWorkers(); renderWorkers(); return issueCode(r.id); }
        d.close(); await reloadWorkers(); renderWorkers();
      } catch (er) { $('#stWMsg').textContent = er.message; }
    });
    if (w) $('#stWOff').addEventListener('click', async () => {
      if (!confirm(w.name + ' 님을 사용 중지할까요? 폰 연결이 바로 끊기고, 지난 기록은 남습니다.')) return;
      try { await call('/api/site/workers/' + w.id, json('PATCH', { active: false })); d.close(); await reloadWorkers(); renderWorkers(); } catch (er) { $('#stWMsg').textContent = er.message; }
    });
  }

  async function cutPhone(w) {
    if (!confirm(w.name + ' 님 폰 연결을 끊을까요?\n그 폰은 더 보내지 못합니다. 아직 못 보낸 기록이 있으면 폰에 남습니다.\n새 폰은 새 등록코드로 등록합니다.')) return;
    try { await call('/api/site/workers/' + w.id + '/disconnect', json('POST')); await reloadWorkers(); renderWorkers(); fx().toast('폰 연결을 끊었습니다'); } catch (e) { onErr(e); }
  }

  async function issueCode(wid) {
    const w = ST.workers.find((x) => x.id === wid) || {};
    if (w.devices && !confirm(w.name + ' 님은 이미 폰이 등록돼 있습니다. 새 폰용 등록코드를 만들까요? (지금 폰도 그대로 쓸 수 있습니다)')) return;
    let r;
    try { r = await call('/api/site/workers/' + wid + '/code', json('POST')); } catch (e) { return onErr(e); }
    const host = (ST.conn.url || '').replace(/^https?:\/\//, '');
    const until = new Date(r.expires_at * 1000);
    const text = '[산림 작업기록 앱 등록]\n서버 주소: ' + host + '\n휴대폰 번호: ' + phone(r.phone) + '\n등록코드: ' + r.code +
      '\n(' + (until.getMonth() + 1) + '/' + until.getDate() + ' ' + until.toTimeString().slice(0, 5) + '까지, 한 번만)';
    dialog('<h2>' + esc(r.name) + ' 님 등록코드</h2><p class="facts">근로자 폰의 「산림 작업기록」 앱 처음 화면에 아래 세 가지를 넣습니다.</p>' +
      '<div class="st-code">' + r.code.slice(0, 3) + ' ' + r.code.slice(3) + '</div>' +
      '<dl class="bz-rows"><div><dt>서버 주소</dt><dd>' + esc(host) + '</dd></div><div><dt>휴대폰 번호</dt><dd>' + esc(phone(r.phone)) + '</dd></div>' +
      '<div><dt>쓸 수 있는 때</dt><dd>' + (until.getMonth() + 1) + '/' + until.getDate() + ' ' + until.toTimeString().slice(0, 5) + '까지 · 한 번만 · 문자 비용 없음</dd></div></dl>' +
      '<p class="facts" style="margin-top:12px">이 창을 닫으면 코드를 다시 볼 수 없습니다 (잊으면 새로 만들기).</p>' +
      '<div class="st-dacts"><button class="ghost" type="button" id="stCopy">문자로 보낼 글 복사</button><span style="flex:1"></span><button class="primary narrow" type="button" data-close>닫기</button></div>');
    $('#stCopy').addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(text); fx().toast('복사했습니다. 문자·카카오톡에 붙여 넣으세요'); } catch (e) { prompt('아래 글을 복사하세요', text); }
    });
    $('#stDialog').addEventListener('close', async () => { await reloadWorkers().catch(() => {}); if (ST.tab === 'workers') renderWorkers(); }, { once: true });
  }

  // ========================= 배정 =========================
  async function renderAssign() {
    if (!ST.apid || !ST.projects.some((p) => p.id === ST.apid)) ST.apid = ST.pid || (ST.projects[0] || {}).id || '';
    const counts = {};
    ST.workers.forEach((w) => w.projects.forEach((p) => { counts[p.project_id] = (counts[p.project_id] || 0) + 1; }));
    $('#stBody').innerHTML = '<div class="st-split"><div class="st-plist"><div class="st-ph"><b>사업 ' + ST.projects.length + '개</b><a href="#/biz" class="linkish">+ 새 사업</a></div>' +
      (ST.projects.length ? ST.projects.map((p) => '<button type="button" class="st-pitem" data-p="' + esc(p.id) + '" aria-current="' + (p.id === ST.apid) + '"><b>' + esc(p.name) + '</b>' +
        '<span class="facts">' + esc(p.status || '') + ' · 근로자 ' + (counts[p.id] || 0) + '명</span></button>').join('')
        : '<p class="st-empty">사업이 없습니다. 사업 메뉴에서 먼저 만드세요.</p>') +
      '</div><div class="st-pmain" id="stAsg"></div></div>';
    $('#stBody').querySelectorAll('[data-p]').forEach((b) => b.addEventListener('click', () => { ST.apid = b.dataset.p; renderAssign(); }));
    if (ST.apid) drawAssign();
  }
  async function drawAssign() {
    const p = ST.projects.find((x) => x.id === ST.apid);
    let rows;
    let groups = [];
    try { rows = await call('/api/site/projects/' + encodeURIComponent(p.id) + '/assignments'); } catch (e) { return onErr(e); }
    try { groups = await call('/api/site/projects/' + encodeURIComponent(p.id) + '/groups'); } catch (e) { groups = null; }  // 옛 서버(0.4.0 이하)면 작업조 없음
    const gname = (id) => ((groups || []).find((g) => g.id === id) || {}).name || '';
    const zoneTxt = (r) => {
      if ((r.zones || []).length) return '개인 ' + r.zones.length + '개';
      const g = (groups || []).find((x) => x.id === r.group_id);
      return g && g.zones.length ? esc(g.name) + ' 구역 ' + g.zones.length + '개' : '전체';
    };
    const have = new Set(rows.map((r) => r.worker_id));
    const free = ST.workers.filter((w) => w.active && !have.has(w.id));
    const t = today();
    const on = (r) => (!r.start_date || r.start_date <= t) && (!r.end_date || r.end_date >= t);
    $('#stAsg').innerHTML = '<h2 class="st-h">' + esc(p.name) + '</h2><p class="facts">배정된 근로자의 폰 앱에서 그 기간에 이 사업을 고를 수 있습니다. 기간을 비우면 계속.</p>' +
      '<p class="facts st-keyline" id="stKey" hidden></p>' +
      '<div class="st-notebar"><button type="button" class="primary st-notebtn" id="stNotes">구역 메모</button><span class="facts">구역마다 근로자 폰 지도에 보일 글을 적고 켜고 끕니다 (폰 지도에는 구역 이름 대신 켠 메모만 보임)</span></div>' +
      (groups ? '<div class="st-groups"><b>작업조</b>' + groups.map((g) => '<span class="st-grp"><b>' + esc(g.name) + '</b> ' + g.members.length + '명 · ' + (g.zones.length ? '구역 ' + g.zones.length + '개' : '구역 전체') +
        ' <button type="button" class="linkish" data-gz="' + g.id + '">구역 지정</button> <button type="button" class="linkish" data-gdel="' + g.id + '">지우기</button></span>').join('') +
        '<button type="button" class="ghost" id="stGAdd">+ 작업조 만들기</button>' +
        '<span class="facts">조에 구역을 주면 조원 모두 그 구역. 한 사람만 다르게 하려면 그 줄의 \'개인 지정\'.</span></div>' : '') +
      '<table class="st-tbl"><thead><tr><th>근로자</th><th>휴대폰</th><th>시작일</th><th>끝날</th><th>오늘</th>' + (groups ? '<th>작업조</th>' : '') + '<th>작업구역</th><th></th></tr></thead><tbody>' +
      (rows.length ? rows.map((r) => '<tr data-a="' + r.id + '" data-w="' + r.worker_id + '"><td><b>' + esc(r.name) + '</b>' + (r.active ? '' : ' <span class="st-chip off">중지</span>') + '</td><td>' + esc(phone(r.phone)) + '</td>' +
        '<td><input type="date" class="st-d" data-k="start_date" value="' + esc(r.start_date) + '"></td><td><input type="date" class="st-d" data-k="end_date" value="' + esc(r.end_date) + '"></td>' +
        '<td>' + (on(r) ? '<span class="st-chip ok">작업 가능</span>' : '<span class="st-chip none">기간 밖</span>') + '</td>' +
        (groups ? '<td><select class="st-gsel" data-ga="' + r.id + '"><option value="">없음</option>' + groups.map((g) => '<option value="' + g.id + '"' + (g.id === r.group_id ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('') + '</select></td>' : '') +
        '<td><span class="st-zt">' + zoneTxt(r) + '</span> <button type="button" class="ghost st-zbtn" data-z="' + r.id + '" title="이 사람만 따로 구역 고르기 (조 구역보다 먼저)">개인 지정</button></td>' +
        '<td class="st-acts"><button class="ghost" data-del="' + r.id + '">빼기</button></td></tr>').join('')
        : '<tr><td colspan="' + (groups ? 8 : 7) + '" class="st-empty">아직 배정된 근로자가 없습니다</td></tr>') +
      '</tbody></table><div id="stZone"></div>' +
      '<form class="st-addrow" id="stAF"><label class="st-f">근로자<select id="stAW" required><option value="">고르세요</option>' +
      free.map((w) => '<option value="' + w.id + '">' + esc(w.name) + ' (' + esc(phone(w.phone)) + ')</option>').join('') + '</select></label>' +
      '<label class="st-f">시작일<input type="date" id="stAS"></label><label class="st-f">끝날<input type="date" id="stAE"></label>' +
      '<button class="primary narrow" type="submit">배정</button>' +
      (free.length ? '' : '<span class="facts">배정할 근로자가 없습니다 — <button type="button" class="linkish" id="stToW">근로자 추가</button></span>') + '</form>';
    const base = '/api/site/projects/' + encodeURIComponent(p.id) + '/assignments';
    const save = async (wid, s, e) => { try { await call(base, json('POST', { worker_id: wid, start_date: s, end_date: e })); await reloadWorkers(); renderAssign(); } catch (er) { onErr(er); drawAssign(); } };
    $('#stAF').addEventListener('submit', (e) => { e.preventDefault(); if ($('#stAW').value) save(+$('#stAW').value, $('#stAS').value, $('#stAE').value); });
    const tw = $('#stToW'); if (tw) tw.addEventListener('click', () => tab('workers'));
    $('#stAsg').querySelectorAll('tr[data-a]').forEach((tr) => tr.querySelectorAll('.st-d').forEach((inp) => inp.addEventListener('change', () => {
      save(+tr.dataset.w, tr.querySelector('[data-k=start_date]').value, tr.querySelector('[data-k=end_date]').value);
    })));
    $('#stAsg').querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
      try { await call('/api/site/assignments/' + b.dataset.del, json('DELETE')); await reloadWorkers(); renderAssign(); } catch (e) { onErr(e); }
    }));
    $('#stAsg').querySelectorAll('[data-z]').forEach((b) => b.addEventListener('click', () => {
      const r = rows.find((x) => String(x.id) === b.dataset.z);
      const g = (groups || []).find((x) => x.id === r.group_id);
      openZones(p, { title: r.name + ' 님 개인 작업구역', zones: r.zones || [],
        hint: g && g.zones.length ? '안 고르면 ' + g.name + ' 구역을 따름' : '안 고르면 ' + (g ? g.name + ' 구역(지금은 전체)' : '사업 경계 전체'),
        save: (keep) => call('/api/site/assignments/' + r.id + '/zones', json('PUT', { zones: keep })) });
    }));
    $('#stAsg').querySelectorAll('[data-gz]').forEach((b) => b.addEventListener('click', () => {
      const g = groups.find((x) => String(x.id) === b.dataset.gz);
      openZones(p, { title: g.name + ' 작업구역 (조원 ' + g.members.length + '명)', zones: g.zones, hint: '안 고르면 사업 경계 전체',
        save: (keep) => call('/api/site/groups/' + g.id, json('PATCH', { zones: keep })) });
    }));
    $('#stAsg').querySelectorAll('[data-gdel]').forEach((b) => b.addEventListener('click', async () => {
      const g = groups.find((x) => String(x.id) === b.dataset.gdel);
      if (!confirm(g.name + ' 을(를) 지울까요? 조원은 조 없음이 됩니다 (개인 구역은 그대로).')) return;
      try { await call('/api/site/groups/' + g.id, json('DELETE')); drawAssign(); } catch (e) { onErr(e); }
    }));
    const ga = $('#stGAdd');
    if (ga) ga.addEventListener('click', async () => {
      const name = (prompt('작업조 이름', (groups.length + 1) + '조') || '').trim();
      if (!name) return;
      try { await call('/api/site/projects/' + encodeURIComponent(p.id) + '/groups', json('POST', { name })); drawAssign(); } catch (e) { onErr(e); }
    });
    $('#stAsg').querySelectorAll('[data-ga]').forEach((sel) => sel.addEventListener('change', async () => {
      try { await call('/api/site/assignments/' + sel.dataset.ga + '/group', json('PUT', { group_id: sel.value ? +sel.value : null })); drawAssign(); } catch (e) { onErr(e); }
    }));
    $('#stNotes').addEventListener('click', () => openNotes(p));
    keyLine();
  }

  // 작업구역 지도 바탕 (구글 XYZ + 지번) + 사업 경계 트랙
  async function zoneMap(p, el) {
    let S = {}; try { S = await fx().api('/api/settings'); } catch (e) { /* 무시 */ }
    const m = L.map(el, { zoomControl: false, zoomSnap: 0.25, maxZoom: 21, minZoom: 6 });
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: 'topright' }).addTo(m);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(m);
    const ly = await fx().mapLayers(S);
    const bn = (Object.keys(ly.bases).find((n) => /구글 위성 \(XYZ\)/.test(n)) || Object.keys(ly.bases).find((n) => /구글 위성/.test(n)) || Object.keys(ly.bases)[0]);  // 위성은 구글 XYZ (사용자 지시)
    if (ly.bases[bn]) ly.bases[bn].addTo(m);
    if (S.has_key) L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?labels=1&v=3', { minZoom: 15, maxNativeZoom: 19, maxZoom: 21, zIndex: 6 }).addTo(m);
    m.setView([37.9, 127.6], 9);
    let tracks = [];
    try { tracks = (await call('/api/biz/projects/' + encodeURIComponent(p.id) + '/boundary')).tracks || []; } catch (e) { fx().toast(e.message); }
    return { m, tracks };
  }
  const trackShape = (t, st) => {
    const a = t.coords[0], z = t.coords[t.coords.length - 1];
    const closed = t.coords.length > 3 && Math.abs(a[0] - z[0]) < 1e-6 && Math.abs(a[1] - z[1]) < 1e-6;
    return closed ? L.polygon(t.coords, st) : L.polyline(t.coords, st);
  };
  // 구역 안 가장자리에서 가장 먼 점과 그 거리(m) — 메모 글상자를 늘 구역 안쪽에 넣으려고 (폰 앱 Inside.kt 와 같은 방법)
  function insideSpot(coords) {
    if (coords.length < 3) return null;
    const lat0 = coords.reduce((a, c) => a + c[0], 0) / coords.length, lon0 = coords.reduce((a, c) => a + c[1], 0) / coords.length;
    const kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
    const xs = coords.map((c) => (c[1] - lon0) * kx), ys = coords.map((c) => (c[0] - lat0) * ky);
    const inside = (x, y) => { let c = false; for (let i = 0, j = xs.length - 1; i < xs.length; j = i++) if ((ys[i] > y) !== (ys[j] > y) && x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]) c = !c; return c; };
    const edge = (x, y) => { let d = Infinity; for (let i = 0, j = xs.length - 1; i < xs.length; j = i++) {
      const dx = xs[i] - xs[j], dy = ys[i] - ys[j], l = dx * dx + dy * dy;
      const t = l ? Math.max(0, Math.min(1, ((x - xs[j]) * dx + (y - ys[j]) * dy) / l)) : 0;
      d = Math.min(d, Math.hypot(x - (xs[j] + t * dx), y - (ys[j] + t * dy))); } return d; };
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), bx = 0, by = 0, best = -1;
    for (let k = 0; k < 3; k++) {
      const n = 24, sx = (x1 - x0) / n, sy = (y1 - y0) / n;
      for (let i = 0; i <= n; i++) for (let j = 0; j <= n; j++) { const x = x0 + i * sx, y = y0 + j * sy; if (!inside(x, y)) continue; const d = edge(x, y); if (d > best) { best = d; bx = x; by = y; } }
      if (best < 0) return null;
      const w = Math.max(sx, sy) * 2; x0 = bx - w; x1 = bx + w; y0 = by - w; y1 = by + w;
    }
    return { lat: lat0 + by / ky, lon: lon0 + bx / kx, r: best };
  }
  const _mctx = document.createElement('canvas').getContext('2d');
  // 메모 글상자: 구역 안 원(반지름 r)에 들어가는 크기로. 너무 작으면 숨김. 한 줄/두 줄 중 크게 들어가는 쪽
  function fitNote(m, el, sp, text) {
    const a = m.latLngToContainerPoint([sp.lat, sp.lon]);
    const b = m.latLngToContainerPoint([sp.lat, sp.lon + sp.r / (111320 * Math.cos(sp.lat * Math.PI / 180))]);
    const r = Math.hypot(b.x - a.x, b.y - a.y) * 0.92;
    _mctx.font = '700 100px sans-serif';
    const lays = [[text]];
    if (text.length >= 4) {
      const mid = text.length / 2; let cut = -1;
      for (let i = 0; i < text.length; i++) if (text[i] === ' ' && (cut < 0 || Math.abs(i - mid) < Math.abs(cut - mid))) cut = i;
      if (cut < 0) cut = Math.floor(mid);
      const l1 = text.slice(0, cut).trim(), l2 = text.slice(cut).trim();
      if (l1 && l2) lays.push([l1, l2]);
    }
    let best = 0, lines = lays[0];
    lays.forEach((l) => {
      const w1 = Math.max(...l.map((x) => _mctx.measureText(x).width)) / 100;
      const bw = w1 + 0.7, bh = l.length * 1.25 + 0.7;
      const ts = 2 * r / Math.hypot(bw, bh);
      if (ts > best) { best = ts; lines = l; }
    });
    const ts = Math.min(best, 15);
    el.style.display = ts < 7 ? 'none' : '';
    el.style.fontSize = ts.toFixed(1) + 'px';
    el.innerHTML = lines.map(esc).join('<br>');
  }
  const shortName = (t) => String(t.name || t.key).split(/[_·]/).pop().trim() || t.name;  // '2026년 …_구역11' → '구역11'

  // ---- 구역 메모: 구역을 누르고 글 적기 + 폰에 보이기 켜고 끄기 (바로 저장). Ctrl+클릭으로 여러 구역을 골라 한 번에 ----
  async function openNotes(p) {
    const box = $('#stZone');
    box.innerHTML = '<div class="st-zone"><div class="st-zhead"><b>구역 메모</b>' +
      '<span class="facts" id="stNN">구역을 눌러 메모·색을 정하세요 (기본 노랑). 여러 구역은 Ctrl 누른 채 클릭해 고른 뒤 \'메모 입력\'. 점선 테두리 = 메모 꺼 둠</span><span class="st-btns">' +
      '<button type="button" class="primary narrow" id="stNSel" hidden>메모 입력</button><button type="button" class="ghost" id="stNClr" hidden>선택 해제</button>' +
      '<button type="button" class="ghost" id="stNOn">모두 켜기</button><button type="button" class="ghost" id="stNOff">모두 끄기</button>' +
      '<button type="button" class="ghost" id="stZX">닫기</button></span></div><div id="stZMap" class="st-zmap"></div></div>';
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    $('#stZX').addEventListener('click', () => { box.innerHTML = ''; });
    const { m, tracks } = await zoneMap(p, 'stZMap');
    const notes = {};
    try { (await call('/api/site/projects/' + encodeURIComponent(p.id) + '/zone-notes')).forEach((n) => { notes[n.key] = n; }); }
    catch (e) { fx().toast(/404/.test(e.message) ? 'NAS 서버를 0.4.2 로 올려야 구역 메모를 쓸 수 있습니다' : e.message); }
    const picked = new Set();
    // 구역 색 (폰 지도에도 이 색). 비면 노랑
    const COLORS = [['', '노랑'], ['#FF3B30', '빨강'], ['#2F80FF', '파랑'], ['#39FF14', '형광'], ['#FF8A1F', '주황'], ['#FF4DC4', '분홍'], ['#FFFFFF', '흰색']];
    const YELLOW = '#FFE14D';
    const colorOf = (n) => (n && n.color) || YELLOW;
    const ink = (c) => { const v = parseInt(c.slice(1), 16); return ((v >> 16) * 299 + ((v >> 8) & 255) * 587 + (v & 255) * 114) / 1000 > 150 ? '#111' : '#fff'; };
    const style = (n, on) => {
      if (on) return { color: '#00E5FF', weight: 6, fillColor: colorOf(n), fillOpacity: 0.45, dashArray: null };
      if (!n) return { color: '#FFFFFF', weight: 2, fillColor: '#FFFFFF', fillOpacity: 0.06, dashArray: '6 6' };
      return { color: colorOf(n), weight: 4, fillColor: colorOf(n), fillOpacity: n.show && n.text ? 0.28 : 0.15, dashArray: n.text && !n.show ? '10 6' : null };
    };
    const G = L.featureGroup().addTo(m);
    const shapes = [];
    const marks = {};   // 구역 key → 메모 글상자 (구역 안쪽, 확대·축소에 맞춰 크기)
    const spots = {};
    const fitAll = () => Object.entries(marks).forEach(([k, mk]) => { const el = mk.getElement() && mk.getElement().firstChild; if (el) fitNote(m, el, spots[k], el.dataset.text); });
    m.on('zoomend', fitAll);
    const paint = (t, sh) => {
      const n = notes[t.key];
      sh.setStyle(style(n, picked.has(t.key)));
      sh.unbindTooltip();
      if (marks[t.key]) { m.removeLayer(marks[t.key]); delete marks[t.key]; }
      if (!(n && n.text)) { sh.bindTooltip(esc(shortName(t)), { permanent: true, direction: 'center', className: 'st-ztip' }); return; }
      if (spots[t.key] === undefined) spots[t.key] = insideSpot(t.coords);
      const sp = spots[t.key];
      if (!sp) return;
      const txt = n.show ? n.text : n.text + ' (꺼짐)';
      const c = n.show ? colorOf(n) : '#9A9A9A';
      const mk = L.marker([sp.lat, sp.lon], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'st-nlbl', iconSize: [0, 0],
        html: '<span data-text="' + esc(txt) + '" style="background:' + c + ';color:' + ink(c) + '"></span>' }) }).addTo(m);
      marks[t.key] = mk;
      fitNote(m, mk.getElement().firstChild, sp, txt);
    };
    const repaint = () => {
      shapes.forEach(([t, sh]) => paint(t, sh));
      $('#stNSel').hidden = $('#stNClr').hidden = !picked.size;
      $('#stNSel').textContent = '메모 입력 (' + picked.size + '개)';
    };
    const put = async (t, text, show, color) => {
      await call('/api/site/projects/' + encodeURIComponent(p.id) + '/zone-notes', json('PUT', { key: t.key, text, show, color }));
      if (text.trim() || color) notes[t.key] = { key: t.key, text: text.trim(), show, color }; else delete notes[t.key];
    };
    // 고른 구역(하나 또는 여럿)에 메모 한 번 입력
    const edit = (list, at) => {
      const ns = list.map((t) => notes[t.key]);
      const same = ns.every((n) => (n ? n.text : '') === (ns[0] ? ns[0].text : ''));
      const n0 = ns.find(Boolean);
      const sameColor = ns.every((n) => ((n && n.color) || '') === ((ns[0] && ns[0].color) || ''));
      let color = sameColor && ns[0] ? ns[0].color || '' : '';
      const div = document.createElement('div');
      div.className = 'st-nform';
      div.innerHTML = '<div class="facts">' + (list.length > 1 ? '구역 ' + list.length + '개에 같은 메모' : esc(list[0].name || list[0].key)) + '</div>' +
        '<textarea maxlength="200" rows="3" placeholder="예) 오전 작업, 급경사 주의">' + esc(same && n0 ? n0.text : '') + '</textarea>' +
        '<label><input type="checkbox"' + (!n0 || n0.show ? ' checked' : '') + '> 메모를 폰 지도에 보이기</label>' +
        '<div class="st-ncol"><span class="facts">구역 색</span>' + COLORS.map(([c, nm]) => '<button type="button" class="st-sw" data-c="' + c + '" title="' + nm + '" style="background:' + (c || YELLOW) + '"></button>').join('') + '</div>' +
        '<div class="st-btns"><button type="button" class="ghost" data-x>지우기</button><button type="button" class="primary narrow" data-s>저장</button></div>';
      const pop = L.popup({ minWidth: 300 }).setLatLng(at).setContent(div).openOn(m);
      const sws = div.querySelectorAll('.st-sw');
      const mark = () => sws.forEach((b) => b.classList.toggle('on', b.dataset.c === color));
      sws.forEach((b) => b.addEventListener('click', () => { color = b.dataset.c; mark(); }));
      mark();
      const go = async (text, c) => {
        try {
          for (const t of list) await put(t, text, div.querySelector('input').checked, c);
          picked.clear(); repaint(); m.closePopup(pop);
          if (list.length > 1) fx().toast('구역 ' + list.length + '개 ' + (text.trim() || c ? '저장' : '지움'));
        } catch (e) { onErr(e); repaint(); }
      };
      div.querySelector('[data-s]').addEventListener('click', () => go(div.querySelector('textarea').value, color));
      div.querySelector('[data-x]').addEventListener('click', () => go('', ''));  // 메모·색 모두 지움
      setTimeout(() => div.querySelector('textarea').focus(), 50);
    };
    const pickedList = () => shapes.filter(([t]) => picked.has(t.key));
    tracks.forEach((t) => {
      const sh = trackShape(t, style(notes[t.key], false)).addTo(G);
      sh.on('click', (e) => {
        const multi = e.originalEvent && (e.originalEvent.ctrlKey || e.originalEvent.metaKey || e.originalEvent.shiftKey);
        if (multi) {  // Ctrl+클릭: 고르기/빼기만
          if (picked.has(t.key)) picked.delete(t.key); else picked.add(t.key);
          repaint();
          return;
        }
        if (picked.size && picked.has(t.key)) {  // 고른 것 중 하나를 그냥 누르면 고른 것 전부 입력
          edit(pickedList().map(([x]) => x), e.latlng);
          return;
        }
        picked.clear(); repaint();
        edit([t], sh.getBounds().getCenter());
      });
      shapes.push([t, sh]);
      paint(t, sh);
    });
    m.invalidateSize();
    const b = G.getBounds(); if (b.isValid()) m.fitBounds(b.pad(0.1), { maxZoom: 18 });
    $('#stNSel').addEventListener('click', () => {
      const l = pickedList();
      if (l.length) edit(l.map(([t]) => t), L.featureGroup(l.map(([, sh]) => sh)).getBounds().getCenter());
    });
    $('#stNClr').addEventListener('click', () => { picked.clear(); repaint(); });
    const all = async (show) => {
      try {
        for (const [t] of shapes) { const n = notes[t.key]; if (n && n.text && n.show !== show) await put(t, n.text, show, n.color || ''); }
        repaint();
        fx().toast(show ? '메모를 모두 켰습니다' : '메모를 모두 껐습니다');
      } catch (e) { onErr(e); repaint(); }
    };
    $('#stNOn').addEventListener('click', () => all(true));
    $('#stNOff').addEventListener('click', () => all(false));
  }


  // ---- 근로자 앱 지번·리 경계: NAS 서버에 브이월드 키가 있어야 함 (관리자만 확인 가능) ----
  async function keyLine() {
    const el = $('#stKey'); if (!el) return;
    let st; try { st = await call('/api/site/admin/vworld-key'); } catch (e) { return; }  // 직원 계정·옛 서버면 숨김
    if (!$('#stKey')) return;
    el.hidden = false;
    el.innerHTML = st.set ? '근로자 앱 지도: 지번·리 경계 쓸 수 있음 (NAS 에 브이월드 키 있음)'
      : '근로자 앱 지도에 지번·리 경계를 보이려면 NAS 에 브이월드 키가 있어야 합니다. <button type="button" class="linkish" id="stKeyPush">이 PC 의 키를 NAS 에 저장</button>';
    const b = $('#stKeyPush');
    if (b) b.addEventListener('click', async () => {
      b.disabled = true;
      try { await fx().api('/api/site-mapkey', { method: 'POST' }); fx().toast('NAS 에 저장했습니다'); keyLine(); } catch (e) { b.disabled = false; fx().toast(e.message); }
    });
  }

  // ---- 작업구역: 사업 경계(경계추출 GPX)의 구역을 눌러 고름 → 그 근로자 폰 지도에는 고른 구역만 ----
  async function openZones(p, r) {
    if (!r) return;
    const box = $('#stZone');
    const sel = new Set(r.zones || []);
    box.innerHTML = '<div class="st-zone"><div class="st-zhead"><b>' + esc(r.title) + '</b>' +
      '<span class="facts" id="stZN"></span><span class="st-btns"><button type="button" class="ghost" id="stZAll">모두 해제 (전체)</button>' +
      '<button type="button" class="ghost" id="stZX">닫기</button><button type="button" class="primary narrow" id="stZS">저장</button></span></div>' +
      '<div id="stZMap" class="st-zmap"></div></div>';
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    $('#stZX').addEventListener('click', () => { box.innerHTML = ''; });
    const { m, tracks } = await zoneMap(p, 'stZMap');
    const note = () => {
      const n = tracks.filter((t) => sel.has(t.key)).length;
      $('#stZN').textContent = !tracks.length ? '이 사업에 저장된 경계가 없습니다 — 경계추출 결과를 사업에 저장하면 고를 수 있습니다'
        : n ? '구역 ' + tracks.length + '개 중 ' + n + '개 고름 — 폰 지도에는 고른 구역만 보입니다'
          : '구역을 눌러 고르세요. ' + (r.hint || '안 고르면 경계 ' + tracks.length + '개가 모두 보입니다');
    };
    const G = L.featureGroup().addTo(m);
    const style = (on) => (on ? { color: '#FFE14D', weight: 4, fillColor: '#FFE14D', fillOpacity: 0.3, dashArray: null }
      : { color: '#FFFFFF', weight: 2, fillColor: '#FFFFFF', fillOpacity: 0.06, dashArray: '6 6' });
    const shapes = [];
    tracks.forEach((t) => {
      const sh = trackShape(t, style(sel.has(t.key))).addTo(G);
      sh.bindTooltip(esc(shortName(t)), { permanent: true, direction: 'center', className: 'st-ztip' });
      sh.bindPopup(esc(t.name || t.key));
      sh.on('click', () => { if (sel.has(t.key)) sel.delete(t.key); else sel.add(t.key); sh.setStyle(style(sel.has(t.key))); note(); });
      shapes.push([t, sh]);
    });
    m.invalidateSize();
    const b = G.getBounds(); if (b.isValid()) m.fitBounds(b.pad(0.1), { maxZoom: 18 });
    note();
    $('#stZAll').addEventListener('click', () => { sel.clear(); shapes.forEach(([t, sh]) => sh.setStyle(style(false))); note(); });
    $('#stZS').addEventListener('click', async () => {
      const keep = tracks.filter((t) => sel.has(t.key)).map((t) => t.key);
      try {
        await r.save(keep);
        fx().toast(r.title + ' 저장했습니다' + (keep.length ? ' (' + keep.length + '개)' : ''));
        drawAssign();
      } catch (e) { onErr(e); }
    });
  }

  // ========================= 동선 보기 =========================
  function renderTrack() {
    ST.day = ST.day || today();
    $('#stBody').innerHTML = '<div class="st-bar">' +
      '<label class="st-f">날짜<input type="date" id="stDay" value="' + ST.day + '" max="' + today() + '"></label>' +
      '<label class="st-f">사업<select id="stPid"><option value="">전체 사업</option>' + ST.projects.map((p) => '<option value="' + esc(p.id) + '"' + (p.id === ST.pid ? ' selected' : '') + '>' + esc(p.name) + '</option>').join('') + '</select></label>' +
      '<label class="st-f">근로자<select id="stWid"><option value="">전체</option>' + ST.workers.map((w) => '<option value="' + w.id + '"' + (String(w.id) === ST.wid ? ' selected' : '') + '>' + esc(w.name) + '</option>').join('') + '</select></label>' +
      '<span class="facts" id="stUpd"></span>' +
      '<span class="st-btns"><button class="ghost st-line" type="button" id="stGpx">GPX 받기</button>' +
      '<button class="primary narrow" type="button" id="stExp">GPX 내보내기</button></span></div>' +
      '<div class="st-track"><div class="st-mapwrap"><div id="stMap" class="st-map"></div>' +
      '<div class="pcbase st-mapctl"><button type="button" class="pccont st-bnd" id="stBnd" title="경계추출 결과를 사업에 저장해 둔 경계 (사업별 색)">사업 경계</button><span class="pccnote" id="stBNote"></span>' +
      '<button type="button" class="pccont" id="stCad" title="지번 붙은 지적도 (15단계부터)">지적도</button><span class="pccnote" id="stCNote"></span>' +
      '<button type="button" class="pccont pcri" id="stRi" title="법정리 경계와 이름 (브이월드)">리 경계</button><span class="pccnote" id="stRNote"></span>' +
      '<select id="stBase" aria-label="바탕지도"></select></div>' +
      '<div class="st-legend" id="stLeg"></div>' +
      '<div class="st-play" id="stPlay"><button type="button" class="primary narrow" id="stPB" title="시간 순서대로 동선 재생">▶ 재생</button>' +
      '<input type="range" id="stPR" min="0" max="1000" value="0" aria-label="재생 위치"><b id="stPT" class="st-pt">--:--</b>' +
      '<select id="stPS" aria-label="재생 속도"><option value="60">1초에 1분</option><option value="300">1초에 5분</option><option value="600" selected>1초에 10분</option><option value="1800">1초에 30분</option></select>' +
      '<button type="button" class="ghost" id="stPX" hidden>재생 끝내기</button></div>' +
      '</div><aside class="st-list" id="stList"></aside></div>';
    const reset = () => { ST.only = null; ST.sel = null; if (PL.on) playExit(); };
    $('#stDay').addEventListener('change', (e) => { ST.day = e.target.value || today(); reset(); loadTrack(true); });
    $('#stPid').addEventListener('change', (e) => { ST.pid = e.target.value; try { localStorage.setItem('fx.sitePid', ST.pid); } catch (er) { /* 무시 */ } reset(); loadTrack(true); });
    $('#stWid').addEventListener('change', (e) => { ST.wid = e.target.value; reset(); loadTrack(true); });
    $('#stGpx').addEventListener('click', () => {
      const wid = ST.sel || ST.wid || ST.only;
      if (!wid) return fx().toast('오른쪽 명단에서 근로자를 누른 뒤 받으세요 (여러 명은 GPX 내보내기)');
      gpx(wid);
    });
    $('#stExp').addEventListener('click', exportDialog);
    $('#stPB').addEventListener('click', () => (PL.run ? playPause() : playStart()));
    $('#stPX').addEventListener('click', playExit);
    $('#stPR').addEventListener('input', (e) => { if (!PL.on && !playEnter()) return; playPause(); PL.t = PL.t0 + (PL.t1 - PL.t0) * e.target.value / 1000; playRender(); });
    $('#stPS').addEventListener('change', (e) => { PL.speed = +e.target.value; });
    PL.speed = +$('#stPS').value;
    buildMap();
    loadTrack(true);
  }

  async function buildMap() {
    let S = {}; try { S = await fx().api('/api/settings'); } catch (e) { /* 무시 */ }
    const el = $('#stMap'); if (!el) return;
    const m = L.map(el, { zoomControl: false, zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, maxZoom: 21, minZoom: 6, preferCanvas: true });
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: 'topright' }).addTo(m);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(m);
    const ly = await fx().mapLayers(S);
    if (!$('#stMap')) return;
    // 바탕지도 (필지정보 통합조회와 같은 목록·같은 선택 기억)
    const sel = $('#stBase');
    sel.innerHTML = Object.keys(ly.bases).map((n) => '<option>' + esc(n) + '</option>').join('');
    let pickB = null; try { pickB = localStorage.getItem('fx.base'); } catch (e) { /* 무시 */ }
    sel.value = ly.bases[pickB] ? pickB : (Object.keys(ly.bases).find((n) => /구글 위성 \(XYZ\)/.test(n)) || Object.keys(ly.bases).find((n) => /구글 위성/.test(n)) || Object.keys(ly.bases)[0]);
    let base = null;
    const setBase = (n) => {
      if (base) m.removeLayer(base);
      base = ly.bases[n]; if (!base) return; base.addTo(m); base.bringToBack();
      if (ly.hyb) { if (/위성/.test(n)) ly.hyb.addTo(m); else m.removeLayer(ly.hyb); }
      try { localStorage.setItem('fx.base', n); } catch (e) { /* 무시 */ }
    };
    sel.addEventListener('change', () => setBase(sel.value));
    setBase(sel.value);
    m.setView([37.9, 127.6], 9);
    ST.map = m; ST.blayer = L.featureGroup().addTo(m); ST.layer = L.featureGroup().addTo(m); ST.bkey = null;
    // 지적도 (지번 붙은 것, 15단계부터)
    const cad = S.has_key ? L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?labels=1&v=3', { updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 2, minZoom: 15, maxNativeZoom: 19, maxZoom: 21, zIndex: 6 }) : null;
    const cadNote = () => { $('#stCNote').textContent = ST.cad && m.getZoom() < 15 ? '더 확대하면 보입니다' : ''; };
    const setCad = () => {
      $('#stCad').classList.toggle('on', ST.cad);
      if (!cad) { $('#stCad').disabled = true; $('#stCad').title = '브이월드 키가 없습니다 (설정에서 넣어 주세요)'; return; }
      if (ST.cad) cad.addTo(m); else m.removeLayer(cad);
      cadNote();
    };
    $('#stCad').addEventListener('click', () => { ST.cad = !ST.cad; save('fx.siteCad', ST.cad); setCad(); });
    m.on('zoomend', cadNote);
    setCad();
    // 리 경계 (필지정보 통합조회와 같은 것)
    const riO = fx().riOverlay(m, $('#stRNote'));
    $('#stRi').classList.toggle('on', ST.ri);
    $('#stRi').addEventListener('click', () => { ST.ri = !ST.ri; save('fx.siteRi', ST.ri); $('#stRi').classList.toggle('on', ST.ri); riO.set(ST.ri); });
    riO.set(ST.ri);
    // 사업 경계
    $('#stBnd').classList.toggle('on', ST.bnd);
    $('#stBnd').addEventListener('click', () => { ST.bnd = !ST.bnd; save('fx.siteBnd', ST.bnd ? '1' : '0'); $('#stBnd').classList.toggle('on', ST.bnd); ST.bkey = null; drawBounds(false); });
    if (window.ResizeObserver) new ResizeObserver(() => m.invalidateSize({ pan: false })).observe(el);
    drawTrack(true);
  }
  function save(k, v) { try { localStorage.setItem(k, v === true ? '1' : v === false ? '' : v); } catch (e) { /* 무시 */ } }

  // ---- 사업 경계: 고른 사업(전체면 이 날 기록이 있는 사업들)의 경계추출 GPX 를 사업별 색으로 ----
  const BCOL = ['#FF5A4F', '#38E1FF', '#FFE14D', '#FF7AD9', '#9DFF5C', '#FFA94D'];
  function boundPids() {
    if (ST.pid) return [ST.pid];
    return [...new Set((ST.sessions || []).map((x) => x.project_id).filter(Boolean))].slice(0, 12);
  }
  async function drawBounds(fit) {
    const m = ST.map, G = ST.blayer; if (!m || !G) return;
    const pids = ST.bnd ? boundPids() : [];
    const key = pids.join(',');
    if (key === ST.bkey) { if (fit) fitTo(ST.sel); return; }
    ST.bkey = key;
    const note = $('#stBNote');
    if (!pids.length) { G.clearLayers(); ST.bleg = ''; legend(); if (note) note.textContent = ''; return; }
    if (note) note.textContent = '불러오는 중';
    const got = await Promise.all(pids.map(async (pid) => {
      if (!ST.bcache[pid]) ST.bcache[pid] = call('/api/biz/projects/' + encodeURIComponent(pid) + '/boundary').then((r) => r.tracks || []).catch((e) => { delete ST.bcache[pid]; return { err: e.message }; });
      return [pid, await ST.bcache[pid]];
    }));
    if (key !== ST.bkey) return;  // 그 사이 다른 사업으로 바뀜
    G.clearLayers();
    const names = (pid) => (ST.projects.find((x) => x.id === pid) || {}).name || ((ST.sessions || []).find((x) => x.project_id === pid) || {}).project || '사업';
    const leg = [], none = [];
    got.forEach(([pid, tr], i) => {
      if (!Array.isArray(tr) || !tr.length) { none.push(names(pid)); return; }
      const c = BCOL[i % BCOL.length], nm = names(pid);
      const grp = L.featureGroup().addTo(G);
      tr.forEach((t) => {
        const a = t.coords[0], z = t.coords[t.coords.length - 1];
        const closed = t.coords.length > 3 && Math.abs(a[0] - z[0]) < 1e-6 && Math.abs(a[1] - z[1]) < 1e-6;
        L.polyline(t.coords, { color: '#000', weight: 6, opacity: 0.45, interactive: false }).addTo(grp);
        (closed ? L.polygon(t.coords, { color: c, weight: 3, fillColor: c, fillOpacity: 0.08 }) : L.polyline(t.coords, { color: c, weight: 3 }))
          .bindTooltip(esc(nm) + (t.name ? ' · ' + esc(t.name) : ''), { sticky: true }).addTo(grp);
      });
      const b = grp.getBounds();
      if (b.isValid()) L.tooltip({ permanent: true, direction: 'top', offset: [0, -4], className: 'st-bname', interactive: false }).setLatLng([b.getNorth(), b.getCenter().lng]).setContent('<span style="border-color:' + c + '">' + esc(nm) + '</span>').addTo(grp);
      leg.push('<span><i class="st-bi" style="border-color:' + c + '"></i>' + esc(nm) + ' 경계</span>');
    });
    G.bringToBack();
    ST.bleg = leg.join('');
    legend();
    if (note) note.textContent = none.length && !leg.length ? '경계 없음 — 경계추출 결과를 사업에 저장하면 보입니다' : '';
    if (fit) fitTo(ST.sel);
  }
  function legend() {
    const leg = $('#stLeg'); if (!leg) return;
    const ws = ST.lastWs || [];
    leg.innerHTML = (ws.length ? ws.map((w) => '<span><i style="background:' + w.color + '"></i>' + esc(w.name) + '</span>').join('') : '') + (ST.bleg || '') +
      (ws.length ? '<span class="facts">점선 = 기록 공백(5분 넘게 빔)</span>' : '');
  }

  async function loadTrack(fit) {
    stopTimer();
    const q = new URLSearchParams({ day: ST.day });
    if (ST.pid) q.set('project_id', ST.pid);
    if (ST.wid) q.set('worker_id', ST.wid);
    try { ST.sessions = await call('/api/site/gps/sessions?' + q); } catch (e) { return onErr(e); }
    // 좌표는 바뀐 세션만 다시 받음 (받은 개수가 같으면 그대로)
    await Promise.all(ST.sessions.map(async (s) => {
      const have = ST.pts[s.uuid];
      if (have && have.n === s.points) return;
      try { ST.pts[s.uuid] = { n: s.points, p: await call('/api/site/gps/sessions/' + encodeURIComponent(s.uuid) + '/points') }; } catch (e) { /* 다음에 */ }
    }));
    ST.assigned = ST.pid ? await call('/api/site/projects/' + encodeURIComponent(ST.pid) + '/assignments').catch(() => []) : [];
    if (!$('#stList')) return;
    const u = $('#stUpd'); if (u) u.textContent = (ST.day === today() ? '1분마다 새로 받음 · ' : '') + '받은 때 ' + new Date().toTimeString().slice(0, 5);
    drawTrack(fit);
    if (ST.day === today()) ST.timer = setTimeout(() => { if (ST.tab === 'track' && $('#stList') && location.hash.startsWith('#/site')) loadTrack(false); }, 60000);
  }
  function stopTimer() { clearTimeout(ST.timer); ST.timer = null; }

  // 근로자별로 세션을 묶어 상태 계산
  function byWorker() {
    const map = new Map();
    ST.sessions.forEach((s) => {
      if (!map.has(s.worker_id)) map.set(s.worker_id, { id: s.worker_id, name: s.worker, ss: [] });
      map.get(s.worker_id).ss.push(s);
    });
    const list = [...map.values()];
    list.forEach((w, i) => {
      w.color = COLORS[i % COLORS.length];
      w.points = w.ss.reduce((a, s) => a + s.points, 0);
      w.missing = w.ss.reduce((a, s) => a + (s.missing || 0), 0);
      w.start = Math.min(...w.ss.map((s) => s.started_at));
      w.last = Math.max(...w.ss.map((s) => s.last_t || s.started_at));
      w.recv = Math.max(...w.ss.map((s) => (s.received_at || 0) * 1000));
      w.open = w.ss.some((s) => !s.ended_at);
      w.end = w.open ? null : Math.max(...w.ss.map((s) => s.ended_at));
      w.reason = w.ss.map((s) => s.end_reason).filter(Boolean).pop() || '';
      w.projects = [...new Set(w.ss.map((s) => s.project || '사업 미지정'))];
      w.gaps = [];
      w.accs = [];
      w.ss.forEach((s) => {
        const P = (ST.pts[s.uuid] || {}).p || [];
        for (let k = 1; k < P.length; k++) if (P[k][0] - P[k - 1][0] > GAP_MS) w.gaps.push([P[k - 1][0], P[k][0]]);
        P.forEach((p) => { if (p[3] != null) w.accs.push(p[3]); });
      });
      w.accs.sort((a, b) => a - b);
      w.acc = w.accs.length ? Math.round(w.accs[w.accs.length >> 1]) : null;
      w.late = w.open && ST.day === today() && Date.now() - w.recv > LATE_MS;
    });
    return list;
  }

  function drawTrack(fit) {
    const ws = byWorker();
    const L_ = ST.layer;
    if (L_) {
      L_.clearLayers();
      ST.wl = {};
      ws.forEach((w) => {
        if (ST.only && +ST.only !== w.id) return;
        const G = ST.wl[w.id] = L.featureGroup().addTo(L_);
        const on = ST.sel === w.id, dim = ST.sel && !on;
        w.ss.forEach((s) => {
          const P = (ST.pts[s.uuid] || {}).p || [];
          let seg = [];
          const flush = () => {
            if (seg.length > 1) {
              L.polyline(seg, { color: '#000', opacity: dim ? 0.25 : 0.55, weight: on ? 9 : 6, interactive: false }).addTo(G);
              L.polyline(seg, { color: w.color, weight: on ? 6 : 3.5, opacity: dim ? 0.45 : 1 }).bindTooltip(w.name).on('click', () => pick(w.id)).addTo(G);
            }
            seg = [];
          };
          for (let k = 0; k < P.length; k++) {
            if (k && P[k][0] - P[k - 1][0] > GAP_MS) {
              flush();
              L.polyline([[P[k - 1][1], P[k - 1][2]], [P[k][1], P[k][2]]], { color: w.color, weight: 2, dashArray: '3 7', opacity: 0.9 })
                .bindTooltip(w.name + ' 기록 공백 ' + hm(P[k - 1][0]) + '~' + hm(P[k][0])).addTo(G);
            }
            seg.push([P[k][1], P[k][2]]);
          }
          flush();
          if (P.length) {
            const a = P[0], z = P[P.length - 1];
            L.circleMarker([a[1], a[2]], { radius: 4, color: '#fff', weight: 1.5, fillColor: w.color, fillOpacity: 1 }).bindTooltip(w.name + ' 시작 ' + hm(a[0])).addTo(G);
            L.circleMarker([z[1], z[2]], { radius: on ? 9 : 7, color: '#fff', weight: 2, fillColor: w.color, fillOpacity: 1 })
              .bindTooltip(w.name + ' 마지막 ' + hm(z[0]) + (z[3] != null ? ' · 정확도 ' + Math.round(z[3]) + 'm' : ''), { permanent: !dim && ws.length <= 8, direction: 'right', className: 'st-tip' })
              .on('click', () => pick(w.id)).addTo(G);
          }
        });
      });
      if (ST.sel && ST.wl[ST.sel]) ST.wl[ST.sel].bringToFront();
      if (fit) fitTo(ST.sel);
    }
    const gb = $('#stGpx'); if (gb) { const w = ws.find((x) => x.id === ST.sel); gb.textContent = w ? 'GPX 받기 · ' + w.name : 'GPX 받기'; }
    ST.lastWs = ws; legend();
    renderList(ws);
    drawBounds(fit);
    if (PL.on) playBuild(ws);
  }

  function renderList(ws) {
    const el = $('#stList'); if (!el) return;
    const seen = new Set(ws.map((w) => w.id));
    const t = ST.day;
    const idle = (ST.pid ? (ST.assigned || []).filter((a) => a.active && (!a.start_date || a.start_date <= t) && (!a.end_date || a.end_date >= t)).map((a) => ({ id: a.worker_id, name: a.name })) : [])
      .filter((a) => !seen.has(a.id) && (!ST.wid || String(a.id) === ST.wid));
    const chip = (w) => w.late ? '<span class="st-chip wait">갱신 지연 ' + ago(w.recv).replace(' 전', '') + '</span>'
      : w.open ? (ST.day === today() ? '<span class="st-chip ok">기록 중</span>' : '<span class="st-chip wait">종료 안 됨</span>')
        : '<span class="st-chip none">작업 끝</span>';
    el.innerHTML = '<div class="st-lh"><b>근로자 ' + (ws.length + idle.length) + '명 <span class="facts">' + esc(t.slice(5)) + '</span></b>' +
      (ws.length ? '<button class="ghost st-line" type="button" id="stAll"' + (ST.sel || ST.only ? '' : ' aria-pressed="true"') + '>전체 보기</button>' : '') + '</div>' +
      ws.map((w) => '<div class="st-w st-click' + (ST.sel === w.id ? ' sel' : '') + '" data-pick="' + w.id + '" tabindex="0" title="누르면 이 사람 동선으로 확대"><div class="st-wt"><span><i style="background:' + w.color + '"></i><b>' + esc(w.name) + '</b></span>' + chip(w) +
        (w.gaps.length ? '<span class="st-chip bad">기록 공백 ' + w.gaps.length + '회</span>' : '') + '</div>' +
        '<div class="facts">' + esc(w.projects.join(', ')) + '</div>' +
        '<div class="st-wd">' + hm(w.start) + ' 시작 · 마지막 기록 ' + hm(w.last) + (w.recv ? ' · 서버 받음 ' + hm(w.recv) : '') + '</div>' +
        '<div class="st-wd">위치 ' + w.points.toLocaleString() + '개' + (w.acc != null ? ' · 정확도 중앙값 ' + w.acc + 'm' : '') +
        (w.missing ? ' · <b>아직 안 온 위치 ' + w.missing + '개</b>' : '') + '</div>' +
        (w.gaps.length ? '<div class="st-wd">' + w.gaps.slice(0, 3).map((g) => hm(g[0]) + '~' + hm(g[1])).join(', ') + (w.gaps.length > 3 ? ' 외' : '') + ' 공백</div>' : '') +
        (w.end ? '<div class="st-wd">' + hm(w.end) + ' ' + esc(w.reason || '작업 종료') + '</div>' : '') +
        (w.late ? '<div class="st-wd st-warn">통신이 안 되는 곳일 수 있음 — 폰에 보관 중이면 연결될 때 들어옵니다</div>' : '') +
        '<div class="st-wb"><button class="ghost" data-only="' + w.id + '">' + (ST.only === w.id ? '모두 보기' : '이 사람만 보기') + '</button><button class="ghost" data-gpx="' + w.id + '">GPX</button></div></div>').join('') +
      idle.map((a) => '<div class="st-w idle"><div class="st-wt"><b>' + esc(a.name) + '</b><span class="facts">기록 없음</span></div><div class="st-wd">배정됨 · 작업 시작 안 함</div></div>').join('') +
      (ws.length + idle.length ? '' : '<p class="st-empty">' + (t === today() ? '오늘' : t) + ' 기록이 없습니다.' + (ST.pid ? '' : '<br>사업을 고르면 배정된 사람 중 기록 없는 사람도 보입니다.') + '</p>');
    el.querySelectorAll('[data-only]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); const id = +b.dataset.only; ST.only = ST.only === id ? null : id; ST.sel = ST.only ? id : ST.sel; drawTrack(true); }));
    el.querySelectorAll('[data-gpx]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); gpx(b.dataset.gpx); }));
    el.querySelectorAll('[data-pick]').forEach((c) => {
      c.addEventListener('click', () => pick(+c.dataset.pick));
      c.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(+c.dataset.pick); } });
    });
    const all = $('#stAll'); if (all) all.addEventListener('click', () => { ST.sel = null; ST.only = null; drawTrack(true); });
  }

  // 근로자 하나 고르기 → 그 사람 동선으로 확대 (다시 누르면 전체)
  function pick(id) {
    ST.sel = ST.sel === id ? null : id;
    if (ST.only && ST.only !== ST.sel) ST.only = null;
    drawTrack(true);
    const c = document.querySelector('[data-pick="' + id + '"]'); if (c && ST.sel) c.scrollIntoView({ block: 'nearest' });
  }
  // 확대: 고른 사람 또는 전체. 오른쪽 '마지막 …' 글자와 아래 범례가 가리지 않게 여백
  function fitTo(id) {
    const m = ST.map, g = id && ST.wl && ST.wl[id] ? ST.wl[id] : ST.layer;
    if (!m || !g) return;
    try {
      const b = L.latLngBounds([]);
      if (g.getLayers().length) b.extend(g.getBounds());
      if (!id && ST.blayer && ST.blayer.getLayers().length) b.extend(ST.blayer.getBounds());  // 전체 보기: 사업 경계까지
      if (!b.isValid()) return;
      m.invalidateSize({ pan: false });
      m.flyToBounds(b, { paddingTopLeft: [48, 48], paddingBottomRight: [230, 90], maxZoom: id ? 18 : 17, duration: 0.6 });
    } catch (e) { /* 무시 */ }
  }

  // ---- 동선 재생: 시간이 흐르면서 근로자별 경로가 그려지고 지금 위치 점이 움직임 ----
  const PL = { on: false, run: false, t: 0, t0: 0, t1: 0, speed: 600, raf: 0, last: 0, lay: null, ws: [] };
  function playBuild(ws) {
    const m = ST.map; if (!m) return false;
    ws = (ws || byWorker()).filter((w) => !(ST.only && +ST.only !== w.id) && !(ST.sel && ST.sel !== w.id));
    PL.ws = ws.map((w) => {
      const P = [];
      w.ss.forEach((s) => ((ST.pts[s.uuid] || {}).p || []).forEach((q) => P.push([q[0], q[1], q[2]])));
      P.sort((a, b) => a[0] - b[0]);
      return { id: w.id, name: w.name, color: w.color, P, k: -1 };
    }).filter((w) => w.P.length);
    if (!PL.ws.length) return false;
    PL.t0 = Math.min(...PL.ws.map((w) => w.P[0][0]));
    PL.t1 = Math.max(...PL.ws.map((w) => w.P[w.P.length - 1][0]));
    PL.t = Math.min(Math.max(PL.t || PL.t0, PL.t0), PL.t1);
    if (PL.lay) m.removeLayer(PL.lay);
    PL.lay = L.layerGroup().addTo(m);
    PL.ws.forEach((w) => {
      w.ghost = L.polyline(w.P.map((q) => [q[1], q[2]]), { color: w.color, weight: 2, opacity: 0.25, interactive: false }).addTo(PL.lay);  // 전체 경로는 흐리게
      w.casing = L.polyline([], { color: '#000', weight: 7, opacity: 0.55, interactive: false }).addTo(PL.lay);
      w.line = L.polyline([], { color: w.color, weight: 4, interactive: false }).addTo(PL.lay);
      w.dot = L.circleMarker([w.P[0][1], w.P[0][2]], { radius: 8, color: '#fff', weight: 2.5, fillColor: w.color, fillOpacity: 1 })
        .bindTooltip(esc(w.name), { permanent: true, direction: 'right', className: 'st-tip' });
      w.k = -1;
    });
    playRender();
    return true;
  }
  function playEnter() {
    if (!ST.map) return false;
    PL.t = 0;
    PL.on = true;
    if (!playBuild()) { PL.on = false; fx().toast('재생할 기록이 없습니다'); return false; }
    if (ST.layer) ST.map.removeLayer(ST.layer);
    $('#stPX').hidden = false; $('#stPlay').classList.add('on');
    fitTo(ST.sel);
    return true;
  }
  function playStart() {
    if (!PL.on && !playEnter()) return;
    if (PL.t >= PL.t1) PL.t = PL.t0;  // 끝까지 봤으면 처음부터
    PL.run = true; PL.last = 0;
    $('#stPB').textContent = '❚❚ 멈춤';
    const step = (ts) => {
      if (!PL.run) return;
      if (PL.last) PL.t += (ts - PL.last) * PL.speed;
      PL.last = ts;
      if (PL.t >= PL.t1) { PL.t = PL.t1; playRender(); playPause(); return; }
      playRender();
      PL.raf = requestAnimationFrame(step);
    };
    PL.raf = requestAnimationFrame(step);
  }
  function playStop() { PL.run = false; cancelAnimationFrame(PL.raf); }
  function playPause() { playStop(); const b = $('#stPB'); if (b) b.textContent = '▶ 재생'; }
  function playExit() {
    playPause();
    PL.on = false; PL.t = 0;
    if (PL.lay && ST.map) ST.map.removeLayer(PL.lay);
    PL.lay = null;
    if (ST.layer && ST.map) ST.layer.addTo(ST.map);
    $('#stPX').hidden = true; $('#stPlay').classList.remove('on');
    $('#stPT').textContent = '--:--'; $('#stPR').value = 0;
  }
  function playRender() {
    const t = PL.t;
    PL.ws.forEach((w) => {
      let lo = 0, hi = w.P.length;  // t 까지 온 점 개수
      while (lo < hi) { const mid = (lo + hi) >> 1; if (w.P[mid][0] <= t) lo = mid + 1; else hi = mid; }
      if (lo === w.k) return;
      w.k = lo;
      const ll = w.P.slice(0, lo).map((q) => [q[1], q[2]]);
      w.casing.setLatLngs(ll); w.line.setLatLngs(ll);
      if (lo) { w.dot.setLatLng(ll[ll.length - 1]); if (!PL.lay.hasLayer(w.dot)) w.dot.addTo(PL.lay); } else if (PL.lay.hasLayer(w.dot)) PL.lay.removeLayer(w.dot);
    });
    const pt = $('#stPT'); if (pt) pt.textContent = hm(t);
    const r = $('#stPR'); if (r && PL.t1 > PL.t0) r.value = Math.round((t - PL.t0) / (PL.t1 - PL.t0) * 1000);
  }

  function exportDialog() {
    const ws = byWorker();
    if (!ws.length) return fx().toast('이 날짜에 내보낼 기록이 없습니다');
    const p = ST.projects.find((x) => x.id === ST.pid);
    const d = dialog('<form method="dialog" id="stXF"><h2>GPX 내보내기</h2><p class="facts">' + esc(ST.day) + ' · ' + esc(p ? p.name : '전체 사업') + '</p>' +
      '<div class="st-xh"><b>근로자</b><span><button type="button" class="linkish" id="stXA">모두</button> · <button type="button" class="linkish" id="stXN">해제</button></span></div>' +
      '<div class="st-xl">' + ws.map((w) => '<label><input type="checkbox" value="' + w.id + '"' + (!ST.sel || ST.sel === w.id ? ' checked' : '') + '><i style="background:' + w.color + '"></i>' + esc(w.name) +
        '<span class="facts">위치 ' + w.points.toLocaleString() + '개</span></label>').join('') + '</div>' +
      '<fieldset class="st-xm"><legend>파일</legend>' +
      '<label><input type="radio" name="stXM" value="one" checked> 한 파일 — 근로자별 트랙으로 (지도 프로그램에서 한 번에 열기)</label>' +
      '<label><input type="radio" name="stXM" value="zip"> 근로자별 파일 따로 (zip 으로 묶음)</label></fieldset>' +
      '<p class="also" id="stXMsg" role="status"></p>' +
      '<div class="st-dacts"><span style="flex:1"></span><button class="ghost" type="button" data-close>취소</button><button class="primary narrow" type="submit" id="stXGo">내보내기</button></div></form>');
    const boxes = () => [...d.querySelectorAll('.st-xl input')];
    const count = () => { const n = boxes().filter((b) => b.checked).length; $('#stXGo').textContent = n ? '내보내기 (' + n + '명)' : '내보내기'; $('#stXGo').disabled = !n; };
    boxes().forEach((b) => b.addEventListener('change', count)); count();
    $('#stXA').addEventListener('click', () => { boxes().forEach((b) => { b.checked = true; }); count(); });
    $('#stXN').addEventListener('click', () => { boxes().forEach((b) => { b.checked = false; }); count(); });
    $('#stXF').addEventListener('submit', (e) => {
      e.preventDefault();
      const ids = boxes().filter((b) => b.checked).map((b) => b.value);
      const mode = d.querySelector('[name=stXM]:checked').value;
      const q = new URLSearchParams({ day: ST.day, workers: ids.join(','), mode, project_name: p ? p.name : '' });
      if (ST.pid) q.set('project_id', ST.pid);
      const a = document.createElement('a'); a.href = '/api/site/gpx-export?' + q; document.body.appendChild(a); a.click(); a.remove();
      d.close(); fx().toast(ids.length + '명 ' + (mode === 'zip' ? '파일 묶음' : 'GPX') + '을 내려받습니다');
    });
  }

  function gpx(wid) {
    // 파일 이름: 날짜_사업명_근로자번호.gpx (이름·전화번호는 넣지 않음)
    const p = ST.projects.find((x) => x.id === ST.pid);
    const name = ST.day.replace(/-/g, '') + '_' + (p ? p.name : '전체사업') + '_' + wid + '.gpx';
    const q = new URLSearchParams({ day: ST.day, worker_id: wid, name });
    if (ST.pid) q.set('project_id', ST.pid);
    const a = document.createElement('a'); a.href = '/api/site/gpx?' + q; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  }

  // ========================= 계정 (사무실 직원) =========================
  const pwOk = (p) => p.length >= 8 && !/^\d+$/.test(p) && !/^[^\d]+$/.test(p);
  async function renderAccounts() {
    let me, users = null;
    try { me = await call('/api/site/me'); } catch (e) { return onErr(e); }
    if (me.role === 'admin') { try { users = await call('/api/site/admin/users'); } catch (e) { return onErr(e); } }
    const isDefault = me.username === 'admin';
    const otherAdmin = users && users.some((u) => u.role === 'admin' && u.active && u.username !== 'admin');
    const adminRow = users && users.find((u) => u.username === 'admin');
    let tip = '';
    if (users && adminRow && adminRow.active) {
      tip = isDefault
        ? (otherAdmin
          ? '<div class="st-tip-box"><b>다음 단계:</b> 지금은 공용 <b>admin</b> 으로 연결돼 있습니다. 아래 <b>내 이름 계정으로 다시 연결</b> 을 누르고 본인 계정으로 연결한 뒤, 이 화면에서 admin 을 <b>사용 중지</b> 하세요.</div>'
          : '<div class="st-tip-box"><b>보안 권장:</b> 공용 아이디 <b>admin</b> 대신 본인 이름 관리자 계정을 쓰세요. ① <b>+ 계정 추가</b> (역할: 관리자) → ② 그 계정으로 다시 연결 → ③ admin 사용 중지.</div>')
        : '<div class="st-tip-box"><b>마지막 단계:</b> 공용 아이디 <b>admin</b> 이 아직 켜져 있습니다. 아래 목록에서 admin 을 <b>사용 중지</b> 하세요.</div>';
    }
    $('#stBody').innerHTML = '<div class="st-acc">' +
      '<section class="st-card"><h2 class="st-h">내 계정</h2><dl class="bz-rows"><div><dt>이름</dt><dd>' + esc(me.display_name) + '</dd></div>' +
      '<div><dt>아이디</dt><dd>' + esc(me.username) + '</dd></div><div><dt>역할</dt><dd>' + (me.role === 'admin' ? '관리자' : '직원') + '</dd></div>' +
      '<div><dt>이 PC</dt><dd>' + esc((ST.conn.url || '').replace(/^https?:\/\//, '')) + '</dd></div></dl>' +
      '<div class="st-dacts"><button class="ghost" type="button" id="stMyPw">내 비밀번호 바꾸기</button><button class="ghost" type="button" id="stRelog">' + (isDefault ? '내 이름 계정으로 다시 연결' : '다른 계정으로 다시 연결') + '</button></div></section>' +
      (users ? tip + '<div class="st-bar" style="margin-top:18px"><h2 class="st-h" style="margin:0">사무실 계정 ' + users.filter((u) => u.active).length + '개</h2>' +
        '<button class="primary narrow" type="button" id="stUAdd">+ 계정 추가</button></div>' +
        '<div class="st-tblwrap"><table class="st-tbl"><thead><tr><th>이름</th><th>아이디</th><th>역할</th><th>상태</th><th></th></tr></thead><tbody>' +
        users.map((u) => '<tr class="' + (u.active ? '' : 'st-off') + '"><td><b>' + esc(u.display_name) + '</b>' + (u.id === me.id ? ' <span class="facts">(나)</span>' : '') + '</td><td>' + esc(u.username) + '</td>' +
          '<td>' + (u.role === 'admin' ? '관리자' : '직원') + '</td><td>' + (u.active ? '<span class="st-chip ok">사용 중</span>' : '<span class="st-chip off">사용 중지</span>') + '</td>' +
          '<td class="st-acts"><button class="ghost" data-uedit="' + u.id + '">고치기</button>' +
          (u.id === me.id ? '' : u.active ? '<button class="ghost st-danger" data-uoff="' + u.id + '">사용 중지</button>' : '<button class="ghost" data-uon="' + u.id + '">다시 사용</button>') + '</td></tr>').join('') +
        '</tbody></table></div><p class="facts st-note">PC 마다 각자 계정으로 연결하면 누가 사업·파일을 고쳤는지 기록에 남습니다. 직원은 사업·현장관리를 쓰고, 관리자는 계정 관리도 합니다. 그만둔 사람·잃어버린 PC 는 <b>사용 중지</b> → 그 계정 연결이 모두 바로 끊깁니다.</p>'
        : '<p class="facts st-note">계정 추가·중지는 관리자 계정에서 합니다.</p>') + '</div>';
    $('#stMyPw').addEventListener('click', () => pwDialog(me));
    $('#stRelog').addEventListener('click', async () => {
      if (!confirm('지금 연결을 끊고 사업 메뉴의 연결 화면으로 갑니다. 다른 계정 아이디·비밀번호로 연결하세요.')) return;
      try { await call('/api/biz/logout', json('POST')); } catch (e) { /* 무시 */ }
      ST.conn = null; location.hash = '#/biz';
    });
    if (!users) return;
    $('#stUAdd').addEventListener('click', () => userDialog(null, me));
    $('#stBody').querySelectorAll('[data-uedit]').forEach((b) => b.addEventListener('click', () => userDialog(users.find((u) => u.id === +b.dataset.uedit), me)));
    const setActive = async (id, on) => {
      const u = users.find((x) => x.id === id);
      if (!on && !confirm(u.display_name + ' (' + u.username + ') 계정을 사용 중지할까요? 그 계정으로 연결된 PC 가 모두 바로 끊깁니다.')) return;
      try { await call('/api/site/admin/users/' + id, json('PATCH', { active: on })); renderAccounts(); fx().toast(on ? '다시 사용합니다' : '사용 중지했습니다'); } catch (e) { onErr(e); }
    };
    $('#stBody').querySelectorAll('[data-uoff]').forEach((b) => b.addEventListener('click', () => setActive(+b.dataset.uoff, false)));
    $('#stBody').querySelectorAll('[data-uon]').forEach((b) => b.addEventListener('click', () => setActive(+b.dataset.uon, true)));
  }

  function userDialog(u, me) {
    const d = dialog('<form method="dialog" id="stUF"><h2>' + (u ? '계정 고치기' : '계정 추가') + '</h2>' +
      '<p class="facts">비밀번호는 8자 이상, 숫자와 문자를 섞어서.' + (u ? ' 비워 두면 그대로.' : '') + '</p>' +
      '<label class="field">이름<input id="stUN" required maxlength="40" value="' + esc(u ? u.display_name : '') + '" placeholder="예: 홍길동"></label>' +
      (u ? '' : '<label class="field">아이디<input id="stUI" required minlength="2" maxlength="40" autocomplete="off" spellcheck="false" placeholder="예: hong"></label>') +
      '<label class="field">' + (u ? '새 비밀번호 (바꿀 때만)' : '비밀번호') + '<input id="stUP" type="password" autocomplete="new-password"' + (u ? '' : ' required') + '></label>' +
      '<label class="field">역할<select id="stUR"' + (u && u.id === me.id ? ' disabled' : '') + '><option value="staff">직원 — 사업·현장관리</option><option value="admin">관리자 — 계정 관리까지</option></select></label>' +
      '<p class="also" id="stUMsg" role="status"></p>' +
      '<div class="st-dacts"><span style="flex:1"></span><button class="ghost" type="button" data-close>취소</button><button class="primary narrow" type="submit">' + (u ? '저장' : '추가') + '</button></div></form>');
    $('#stUR').value = u ? u.role : (me.username === 'admin' ? 'admin' : 'staff');
    $('#stUF').addEventListener('submit', async (e) => {
      e.preventDefault();
      const pw = $('#stUP').value;
      if ((pw || !u) && !pwOk(pw)) { $('#stUMsg').textContent = '비밀번호는 8자 이상, 숫자와 문자를 섞어 주세요'; return; }
      const body = { display_name: $('#stUN').value.trim() };
      if (!(u && u.id === me.id)) body.role = $('#stUR').value;
      if (pw) body.password = pw;
      try {
        if (u) await call('/api/site/admin/users/' + u.id, json('PATCH', body));
        else await call('/api/site/admin/users', json('POST', Object.assign(body, { username: $('#stUI').value.trim() })));
        d.close(); renderAccounts();
        fx().toast(u ? '저장했습니다' + (pw ? ' (그 계정의 연결은 끊겨 새 비밀번호로 다시 연결)' : '') : '계정을 만들었습니다');
      } catch (er) { $('#stUMsg').textContent = er.message; }
    });
  }

  function pwDialog() {
    const d = dialog('<form method="dialog" id="stPF"><h2>내 비밀번호 바꾸기</h2><p class="facts">8자 이상, 숫자와 문자를 섞어서. 이 PC 연결은 그대로, 다른 PC 연결은 끊깁니다.</p>' +
      '<label class="field">지금 비밀번호<input id="stP0" type="password" required autocomplete="current-password"></label>' +
      '<label class="field">새 비밀번호<input id="stP1" type="password" required autocomplete="new-password"></label>' +
      '<label class="field">한 번 더<input id="stP2" type="password" required autocomplete="new-password"></label>' +
      '<p class="also" id="stPMsg" role="status"></p><div class="st-dacts"><span style="flex:1"></span><button class="ghost" type="button" data-close>취소</button><button class="primary narrow" type="submit">바꾸기</button></div></form>');
    $('#stPF').addEventListener('submit', async (e) => {
      e.preventDefault();
      const a = $('#stP1').value;
      if (a !== $('#stP2').value) { $('#stPMsg').textContent = '두 새 비밀번호가 다릅니다'; return; }
      if (!pwOk(a)) { $('#stPMsg').textContent = '8자 이상, 숫자와 문자를 섞어 주세요'; return; }
      try { await call('/api/site/me/password', json('POST', { current: $('#stP0').value, new: a })); d.close(); fx().toast('비밀번호를 바꿨습니다'); } catch (er) { $('#stPMsg').textContent = er.message; }
    });
  }

  window.FXSite = { open, stop: stopTimer };
})();
