// 나라장터 입찰정보: 산림사업 입찰공고 찾기와 낙찰 결과
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  let rendered = false;
  function open() {
    if (rendered) return;
    rendered = true;
    $('#bidPanel').innerHTML =
      '<section class="sec"><div class="sec-head"><h3>공고 찾기</h3></div>' +
      '<label class="field">공고명에 들어간 말<input id="bidQ" value="숲가꾸기" spellcheck="false"></label>' +
      '<div class="lay-list">' + ['숲가꾸기', '조림', '방제', '예방나무주사', '사방', '임도', '산불예방'].map((k) => '<button class="mini" type="button" data-kw="' + k + '">' + k + '</button>').join('') + '</div>' +
      '<label class="field">발주기관 (선택)<input id="bidOrg" placeholder="예: 철원군" spellcheck="false"></label>' +
      '<div class="grid2"><label class="field">기간<select id="bidDays"><option value="7">최근 7일</option><option value="30" selected>최근 30일</option><option value="90">최근 90일</option></select></label>' +
      '<label class="field">구분<select id="bidKind"><option value="all">공사·용역</option><option value="cnstwk">공사</option><option value="servc">용역</option></select></label></div>' +
      '<button class="primary" type="button" id="bidSearch">찾기</button><p class="also" id="bidMsg" role="status" aria-live="polite"></p></section>' +
      '<section class="sec"><div class="sec-head"><h3>사업분석으로 보내기</h3></div><p class="also">낙찰 결과가 있는 공고를 고르면 낙찰금액·낙찰률이 사업분석의 원가계산에 바로 들어갑니다.</p></section>';
    $('#bidContent').innerHTML =
      '<table class="btable"><thead><tr><th>공고번호</th><th>공고명</th><th>발주기관</th><th>공고일</th><th>마감</th><th class="num">추정가격</th><th>낙찰</th></tr></thead>' +
      '<tbody><tr><td colspan="7" class="also">오른쪽에서 찾으면 여기에 공고가 나옵니다.</td></tr></tbody></table>';
    document.querySelectorAll('#bidPanel button[data-kw]').forEach((b) => b.addEventListener('click', () => { $('#bidQ').value = b.dataset.kw; }));
    $('#bidSearch').addEventListener('click', () => { $('#bidMsg').textContent = '조회 기능을 붙이는 중입니다. (다음 단계)'; });
  }
  window.FXBids = { open };
})();
