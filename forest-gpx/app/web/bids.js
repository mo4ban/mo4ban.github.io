// 나라장터 입찰정보: 산림사업 입찰공고 찾기와 낙찰 결과
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s);
  const won = (n) => fx().won(n);
  const ST = { rows: [], openOnly: false, res: null };
  let rendered = false;

  // 나라장터 날짜 '2026-11-20 10:00:00' / '202611201000' → '11-20 10:00'
  function dt(s) {
    if (!s) return '-';
    const d = String(s).replace(/[^0-9]/g, '');
    if (d.length < 8) return esc(s);
    return d.slice(4, 6) + '-' + d.slice(6, 8) + (d.length >= 12 ? ' ' + d.slice(8, 10) + ':' + d.slice(10, 12) : '');
  }
  function closed(s) {
    const d = String(s || '').replace(/[^0-9]/g, '');
    if (d.length < 12) return false;
    const t = new Date(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8), +d.slice(8, 10), +d.slice(10, 12));
    return t < new Date();
  }

  async function open() {
    if (!rendered) { render(); rendered = true; }
    try {
      const s = await fx().api('/api/settings');
      $('#bidStatus').textContent = s.has_koneps ? '입찰공고 키 (끝자리 ' + s.koneps_tail + ')' + (s.has_koneps_award ? ' · 낙찰 키 (끝자리 ' + s.koneps_award_tail + ')' : ' · 낙찰도 같은 키') : '입찰공고정보서비스 키가 없습니다. 오른쪽 위 설정에서 넣어 주세요.';
    } catch (e) { /* 무시 */ }
  }

  function render() {
    $('#bidPanel').innerHTML =
      '<section class="sec"><div class="sec-head"><h3>공고 찾기</h3></div>' +
      '<form id="bidForm"><label class="field">공고명에 들어간 말<input id="bidQ" placeholder="비우면 모든 공고" spellcheck="false"></label>' +
      '<div class="lay-list">' + ['숲가꾸기', '조림', '방제', '나무주사', '사방', '임도', '산불', '숲길', '산림'].map((k) => '<button class="mini" type="button" data-kw="' + k + '">' + k + '</button>').join('') + '</div>' +
      '<label class="field">공고기관 (선택)<input id="bidOrg" placeholder="예: 철원군" spellcheck="false"></label>' +
      '<label class="field">업종 코드 (선택)<input id="bidInd" list="bidIndList" placeholder="예: 1475 = 산림사업법인(숲가꾸기 및 병해충방제)" spellcheck="false"><datalist id="bidIndList"></datalist></label>' +
      '<div class="grid2"><label class="field">참가제한지역 시·도<select id="bidSido"><option value="">전체</option></select></label>' +
      '<label class="field">시·군·구<select id="bidSgg"><option value="">전체</option></select></label></div>' +
      '<div class="grid2"><label class="field">기간<select id="bidDays"><option value="7">최근 7일</option><option value="14">최근 14일</option><option value="30" selected>최근 30일</option><option value="60">최근 60일</option><option value="90">최근 90일</option></select></label>' +
      '<label class="field">구분<select id="bidKind"><option value="all">공사·용역</option><option value="cnstwk">공사</option><option value="servc">용역</option></select></label></div>' +
      '<label class="check"><input type="checkbox" id="bidOpen"> 마감 안 된 공고만</label>' +
      '<button class="primary" type="submit" id="bidSearch">찾기</button></form><p class="also" id="bidMsg" role="status" aria-live="polite"></p></section>' +
      '<section class="sec" id="bidStats"></section>' +
      '<section class="sec"><div class="sec-head"><h3>사업분석으로 보내기</h3></div><p class="also">낙찰 결과가 있는 공고의 <b>사업분석</b> 버튼을 누르면 낙찰금액·낙찰률이 사업분석의 원가계산에 들어갑니다. 공고명을 누르면 나라장터 공고 화면이 열립니다.</p>' +
      '<p class="also">기간이 길수록 조달청에 묻는 횟수가 늘어납니다 (7일마다 1번씩, 공사·용역 따로). 개발용 키는 하루 1,000번까지입니다.</p></section>';
    $('#bidContent').innerHTML = '<p class="also">오른쪽에서 찾으면 여기에 공고가 나옵니다.</p>';
    document.querySelectorAll('#bidPanel button[data-kw]').forEach((b) => b.addEventListener('click', () => { $('#bidQ').value = b.dataset.kw; search(); }));
    fillInd();
    // 기본값: 업종 1475, 지역 철원군. 한 번 찾은 조건은 다음에 그대로 둔다
    let last = {}; try { last = JSON.parse(localStorage.getItem('fx.bidForm') || '{}'); } catch (e) { /* 무시 */ }
    const dflt = { bidQ: '', bidOrg: '', bidInd: '1475' };
    Object.keys(dflt).forEach((k) => { $('#' + k).value = last[k] != null ? last[k] : dflt[k]; });
    fillRegions(last.bidSido != null ? last.bidSido : '강원특별자치도', last.bidSgg != null ? last.bidSgg : '철원군');
    $('#bidForm').addEventListener('submit', (e) => { e.preventDefault(); search(); });
    $('#bidOpen').addEventListener('change', (e) => { ST.openOnly = e.target.checked; table(); });
  }

  // 참가제한지역: 나라장터와 같이 시·도 → 시·군·구 (법정동 코드로 검색)
  let REG = [];
  async function fillRegions(sido, sgg) {
    try { REG = await fx().api('/api/regions'); } catch (e) { REG = []; }
    const sd = $('#bidSido');
    const sidos = REG.filter((r) => !r.sigungu).map((r) => r.sido);
    sd.innerHTML = '<option value="">전체</option>' + sidos.map((x) => '<option>' + esc(x) + '</option>').join('');
    sd.value = sidos.includes(sido) ? sido : '';
    const fillSgg = (want) => {
      const xs = REG.filter((r) => r.sigungu && r.sido === sd.value).map((r) => r.sigungu);
      $('#bidSgg').innerHTML = '<option value="">' + (sd.value ? sd.value + ' 전체' : '전체') + '</option>' + xs.map((x) => '<option>' + esc(x) + '</option>').join('');
      $('#bidSgg').value = xs.includes(want) ? want : '';
    };
    fillSgg(sgg);
    sd.addEventListener('change', () => fillSgg(''));
  }
  // 한 번 쓴 업종(종목)은 목록으로 다시 고를 수 있게
  function fillInd() {
    let xs = []; try { xs = JSON.parse(localStorage.getItem('fx.bidInd') || '[]'); } catch (e) { /* 무시 */ }
    const dl = $('#bidIndList'); if (dl) dl.innerHTML = xs.map((x) => '<option value="' + esc(x) + '"></option>').join('');
  }
  async function search() {
    const q = $('#bidQ').value.trim();
    const btn = $('#bidSearch'); btn.disabled = true;
    $('#bidMsg').textContent = '나라장터에서 찾는 중 (기간이 길면 조금 걸립니다)';
    $('#bidContent').innerHTML = '<p class="also">찾는 중</p>';
    try {
      const ind = $('#bidInd').value.trim();
      const sido = $('#bidSido').value; const sgg = $('#bidSgg').value;
      try { localStorage.setItem('fx.bidForm', JSON.stringify({ bidQ: q, bidOrg: $('#bidOrg').value.trim(), bidInd: ind, bidSido: sido, bidSgg: sgg })); } catch (e) { /* 무시 */ }
      if (ind) { try { const xs = JSON.parse(localStorage.getItem('fx.bidInd') || '[]').filter((x) => x !== ind); xs.unshift(ind); localStorage.setItem('fx.bidInd', JSON.stringify(xs.slice(0, 12))); } catch (e) { /* 무시 */ } fillInd(); }
      const p = new URLSearchParams({ q, days: $('#bidDays').value, kind: $('#bidKind').value, org: $('#bidOrg').value.trim(), region: (sido + ' ' + sgg).trim(), industry: ind });
      ST.res = await fx().api('/api/bids?' + p.toString());
      ST.rows = ST.res.bids;
      $('#bidMsg').textContent = ST.rows.length + '건' + (ST.res.steps && ST.res.steps.length ? ' (' + ST.res.steps.join(' · ') + ')' : '') + (ST.res.notice_error ? ' — ' + ST.res.notice_error : '') + (ST.res.award_error ? ' (낙찰 결과는 못 불러옴: ' + ST.res.award_error + ' — 낙찰정보서비스도 활용신청이 필요합니다)' : '');
      if (ST.res.region_relaxed) ST.relaxNote = '입력한 지역 공고는 없어서 나머지 조건에 맞는 공고를 모두 보여 줍니다. 공고마다 참가 지역을 확인하세요.'; else ST.relaxNote = '';
      table(); stats();
    } catch (e) {
      $('#bidMsg').textContent = e.message;
      $('#bidContent').innerHTML = '<p class="also">' + esc(e.message) + '</p>';
    } finally { btn.disabled = false; }
  }

  function table() {
    const rows = ST.rows.filter((r) => !ST.openOnly || !closed(r.close));
    if (!rows.length) { $('#bidContent').innerHTML = '<p class="also">조건에 맞는 공고가 없습니다.</p>'; return; }
    const h = '<table class="btable bidtable"><thead><tr><th>구분</th><th>공고명</th><th>공고기관</th><th>공고</th><th>마감</th><th class="num">추정가격</th><th>낙찰</th><th></th></tr></thead><tbody>' +
      rows.map((r, i) => {
        const a = r.award;
        const name = r.url ? '<a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.name) + '</a>' : esc(r.name);
        return '<tr' + (closed(r.close) ? ' class="past"' : '') + '><td class="nowrap">' + esc(r.kind) + '</td>' +
          '<td>' + name + '<br><span class="state num">' + esc(r.bid_no) + '-' + esc(r.bid_ord) + (r.method ? ' · ' + esc(r.method) : '') + '</span></td>' +
          '<td>' + esc(r.org) + (r.demand && r.demand !== r.org ? '<br><span class="state">' + esc(r.demand) + '</span>' : '') + (r.region ? '<br><span class="state">참가 지역: ' + esc(r.region) + '</span>' : '') + '</td>' +
          '<td class="nowrap num">' + dt(r.posted) + '</td><td class="nowrap num">' + dt(r.close) + '</td>' +
          '<td class="num">' + won(r.presmpt) + '</td>' +
          '<td>' + (a ? '<b>' + esc(a.winner || '-') + '</b><br><span class="num">' + won(a.amount) + '원 · ' + (a.rate != null ? a.rate + '%' : '-') + '</span>' + (a.participants ? '<br><span class="state">' + a.participants + '곳 참가</span>' : '') : '<span class="state">' + (closed(r.close) ? '결과 대기' : '입찰 중') + '</span>') + '</td>' +
          '<td>' + (a && (a.amount || a.rate) ? '<button class="mini" type="button" data-send="' + i + '">사업분석</button>' : '') + '</td></tr>';
      }).join('') + '</tbody></table>';
    $('#bidContent').innerHTML = (ST.relaxNote ? '<p class="also"><b>' + esc(ST.relaxNote) + '</b></p>' : '') + h;
    $('#bidContent').querySelectorAll('button[data-send]').forEach((b) => b.addEventListener('click', () => {
      const r = rows[Number(b.dataset.send)];
      fx().setAward(Object.assign({}, r.award, { name: r.name }));
      fx().toast('낙찰 결과를 사업분석으로 보냈습니다: ' + r.name);
      fx().go('#/analysis');
    }));
  }

  function stats() {
    const rates = ST.rows.map((r) => r.award && r.award.rate).filter((v) => v != null && v > 0);
    const box = $('#bidStats');
    if (!rates.length) { box.innerHTML = ''; return; }
    const avg = rates.reduce((a, b) => a + b, 0) / rates.length;
    const sorted = rates.slice().sort((a, b) => a - b);
    const mid = sorted[Math.floor(sorted.length / 2)];
    box.innerHTML = '<div class="sec-head"><h3>찾은 공고의 낙찰률</h3></div>' +
      '<p class="facts">' + rates.length + '건, 평균 <b class="num">' + avg.toFixed(3) + '%</b>, 가운데 값 <span class="num">' + mid.toFixed(3) + '%</span></p>' +
      '<p class="facts">가장 낮음 <span class="num">' + sorted[0].toFixed(3) + '%</span>, 가장 높음 <span class="num">' + sorted[sorted.length - 1].toFixed(3) + '%</span></p>' +
      '<p class="also">같은 말이 들어간 최근 공고의 낙찰률입니다. 투찰 금액을 정할 때 참고하세요.</p>';
  }
  window.FXBids = { open };
})();
