// 폰 웹 「입찰」 — 나라장터 공고·낙찰 찾기 (보기만, PC 입찰정보와 같은 검색)
(function () {
  'use strict';
  const F = window.FM;
  const { $, esc, api, toast, sheet, won } = F;
  const KW = ['숲가꾸기', '산불', '사방', '임도', '조림', '방제', '나무주사', '숲길'];
  const B = { q: '숲가꾸기', sido: '', sgg: '', days: '30', show: 'open', res: null, regs: null, at: '' };
  try { Object.assign(B, JSON.parse(localStorage.getItem('fm.bidf') || '{}'), { res: null }); } catch (e) { /* 무시 */ }
  const keep = () => F.save('fm.bidf', JSON.stringify({ q: B.q, sido: B.sido, sgg: B.sgg, days: B.days, show: B.show }));
  const when = (s) => { const m = String(s || '').match(/(\d{4})[/.-](\d{2})[/.-](\d{2})(?:\s+(\d{2}):(\d{2}))?/); return m ? new Date(+m[1], m[2] - 1, +m[3], +(m[4] || 23), +(m[5] || 59)) : null; };
  const closed = (r) => { const d = when(r.close); return d ? d < new Date() : false; };
  function dday(r) {
    const d = when(r.close); if (!d) return r.state ? '<span class="chip none">' + esc(r.state) + '</span>' : '';
    if (d < new Date()) return r.award ? '<span class="chip ok">낙찰</span>' : '<span class="chip none">마감</span>';
    const n = Math.ceil((d - new Date()) / 864e5);
    return '<span class="dday">마감 ' + (n <= 0 ? '오늘' : 'D-' + n) + '</span>';
  }

  async function render() {
    if (!B.regs) { try { B.regs = await api('/api/m/regions'); } catch (e) { B.regs = []; } }
    const sidos = B.regs.filter((r) => !r.sigungu).map((r) => r.sido);
    const sggs = B.regs.filter((r) => r.sigungu && r.sido === B.sido).map((r) => r.sigungu);
    F.main().innerHTML = '<form id="bf" role="search"><div class="bar"><input class="search" id="bq" type="search" style="margin:0" placeholder="공고명 (예: 숲가꾸기)" value="' + esc(B.q) + '" enterkeyhint="search"><button class="btn primary" style="flex:0 0 auto">찾기</button></div>' +
      '<div class="chips">' + KW.map((k) => '<button type="button" data-kw="' + k + '" aria-pressed="' + (B.q === k) + '">' + k + '</button>').join('') + '</div>' +
      '<div class="bar"><select class="sel" id="bsd" aria-label="참가 지역 시·도"><option value="">지역 전체</option>' + sidos.map((x) => '<option' + (x === B.sido ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select>' +
      '<select class="sel" id="bsg" aria-label="시·군·구"' + (B.sido ? '' : ' disabled') + '><option value="">' + (B.sido ? '시·군 전체' : '-') + '</option>' + sggs.map((x) => '<option' + (x === B.sgg ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select>' +
      '<select class="sel" id="bdy" aria-label="기간" style="flex:0 0 96px">' + [['7', '1주'], ['30', '1달'], ['90', '3달']].map(([v, t]) => '<option value="' + v + '"' + (B.days === v ? ' selected' : '') + '>' + t + '</option>').join('') + '</select></div></form>' +
      '<div class="chips" role="group" aria-label="보기">' + [['open', '공고 (입찰 중)'], ['done', '낙찰·마감'], ['all', '전체']].map(([v, t]) => '<button type="button" data-sh="' + v + '" aria-pressed="' + (B.show === v) + '">' + t + '</button>').join('') + '</div>' +
      '<p class="muted" id="bm"></p><div id="bl"></div>';
    $('#bf').addEventListener('submit', (e) => { e.preventDefault(); B.q = $('#bq').value.trim(); keep(); find(); });
    F.main().querySelectorAll('[data-kw]').forEach((b) => b.addEventListener('click', () => { B.q = b.dataset.kw; keep(); render().then(find); }));
    F.main().querySelectorAll('[data-sh]').forEach((b) => b.addEventListener('click', () => { B.show = b.dataset.sh; keep(); F.main().querySelectorAll('[data-sh]').forEach((x) => x.setAttribute('aria-pressed', x === b)); draw(); }));
    $('#bsd').addEventListener('change', (e) => { B.sido = e.target.value; B.sgg = ''; keep(); render().then(find); });
    $('#bsg').addEventListener('change', (e) => { B.sgg = e.target.value; keep(); find(); });
    $('#bdy').addEventListener('change', (e) => { B.days = e.target.value; keep(); find(); });
    if (B.res) draw(); else find();
  }
  async function find() {
    const el = $('#bl'); if (!el) return;
    el.innerHTML = '<p class="empty">나라장터에서 찾는 중 (10초쯤)</p>'; $('#bm').textContent = '';
    const p = new URLSearchParams({ q: B.q, days: B.days, region: (B.sido + ' ' + B.sgg).trim() });
    try { B.res = await api('/api/m/bids?' + p); B.at = new Date().toTimeString().slice(0, 5); } catch (e) { if ($('#bl')) $('#bl').innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
    if (F.S.tab === 'bids') draw();
  }
  function draw() {
    const el = $('#bl'); if (!el || !B.res) return;
    const all = (B.res.bids || []).slice().sort((a, b) => String(b.posted || '').localeCompare(String(a.posted || '')));
    const rows = all.filter((r) => B.show === 'all' || (B.show === 'open' ? !closed(r) : closed(r)));
    $('#bm').textContent = '찾은 공고 ' + all.length + '건 · 보이는 것 ' + rows.length + '건 · ' + B.at + ' 확인' +
      ((B.res.steps || []).length ? ' · ' + B.res.steps.join(' · ') : '') + (B.res.award_error ? ' · 낙찰: ' + B.res.award_error : '');
    el.innerHTML = rows.length ? rows.map((r, i) => '<button type="button" class="card bc" data-i="' + all.indexOf(r) + '"><b>' + esc(r.name) + '</b>' +
      '<span class="pl"><span>' + esc(r.org || '') + ' · ' + esc(r.bid_no) + '</span>' + dday(r) + '</span>' +
      '<span class="pl"><span>' + (r.award && r.award.winner ? '낙찰 ' + esc(r.award.winner) : esc(r.kind || '') + (r.close ? ' · 마감 ' + esc(String(r.close).slice(5, 16)) : '')) + '</span><b class="num">' +
      (r.award && r.award.amount ? won(Number(r.award.amount)) : r.presmpt ? won(Number(r.presmpt)) : '') + '</b></span></button>').join('')
      : '<p class="empty">' + (all.length ? '이 보기에 맞는 공고가 없습니다' : '찾은 공고가 없습니다. 기간을 늘리거나 지역을 넓혀 보세요') + '</p>';
    el.querySelectorAll('[data-i]').forEach((b) => b.addEventListener('click', () => one(all[+b.dataset.i])));
  }
  function one(r) {
    const row = (k, v) => v ? '<dt>' + k + '</dt><dd>' + v + '</dd>' : '';
    const a = r.award || {};
    const no = r.bid_no + (r.bid_ord ? '-' + r.bid_ord : '');
    sheet('<h2>' + esc(r.name) + '</h2><dl class="kv">' + row('공고번호', esc(no)) + row('구분', esc(r.kind)) + row('공고기관', esc(r.org)) +
      row('수요기관', r.demand && r.demand !== r.org ? esc(r.demand) : '') + row('참가 지역', esc(r.region || '')) + row('게시', esc(r.posted)) + row('마감', esc(r.close)) + row('개찰', esc(r.open)) +
      row('추정가격', r.presmpt ? won(Number(r.presmpt)) + ' (' + Number(r.presmpt).toLocaleString('ko-KR') + '원)' : '') + row('배정예산', r.budget ? won(Number(r.budget)) : '') +
      row('낙찰방법', esc(r.award_method || r.method)) + row('상태', esc(r.state)) +
      row('낙찰업체', esc(a.winner)) + row('낙찰금액', a.amount ? won(Number(a.amount)) + (a.rate ? ' (' + esc(a.rate) + '%)' : '') : '') + row('참가', a.participants ? esc(a.participants) + '곳' : '') + '</dl>' +
      '<div class="stack">' + (r.url ? '<a class="btn primary wide" href="' + esc(r.url) + '" target="_blank" rel="noopener">나라장터 원문</a>' : '') +
      '<button class="btn ' + (r.url ? '' : 'primary ') + 'wide" type="button" id="bcp">공고번호 복사 (나라장터에서 찾기)</button>' +
      '<a class="btn wide" href="https://www.g2b.go.kr/" target="_blank" rel="noopener">나라장터 열기</a><button class="btn wide" type="button" data-close>닫기</button></div>');
    $('#bcp').addEventListener('click', async () => { try { await navigator.clipboard.writeText(no); toast('복사했습니다: ' + no); } catch (e) { prompt('공고번호', no); } });
  }

  F.VIEWS.bids = () => render().catch((e) => F.fail(e));
})();
