// 준공사진: 회사 NAS 준공사진 서버(junkong) 연동 화면
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  let rendered = false;
  function open() {
    if (rendered) return;
    rendered = true;
    const esc = window.FX.esc;
    $('#phPanel').innerHTML =
      '<section class="sec"><div class="sec-head"><h3>서버 로그인</h3></div>' +
      '<p class="also">준공사진 앱(내부용)과 같은 회사 NAS 서버, 같은 직원 계정으로 로그인합니다. 비밀번호는 저장하지 않고 로그인 표만 이 PC 에 둡니다.</p>' +
      '<label class="field">서버 주소<input id="phUrl" placeholder="예: https://회사주소.myds.me:5443" autocomplete="url" spellcheck="false"></label>' +
      '<label class="field">아이디<input id="phUser" autocomplete="username" spellcheck="false"></label>' +
      '<label class="field">비밀번호<input id="phPass" type="password" autocomplete="current-password"></label>' +
      '<button class="primary" type="button" id="phLogin">로그인</button>' +
      '<p class="also" id="phMsg" role="status" aria-live="polite"></p></section>' +
      '<section class="sec"><div class="sec-head"><h3>사업과 연결</h3></div><p class="also">사업분석에서 연 설계서의 사업명과 비슷한 현장을 자동으로 찾아 보여줍니다.</p></section>';
    $('#phContent').innerHTML =
      '<h3>현장 사진</h3><p class="also">왼쪽에서 현장을 고르면 작업 전·중·후 사진이 세트별로 나옵니다. 사진을 누르면 크게 보고, 찍은 위치(좌표)와 주소, 찍은 사람이 함께 나옵니다.</p>' +
      '<div class="photo-grid" aria-hidden="true">' + ['작업 전', '작업 중', '작업 후'].map((t) => '<figure><img alt="" src="data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"/>') + '"><figcaption>' + esc(t) + '</figcaption></figure>').join('') + '</div>';
    $('#phLogin').addEventListener('click', () => { $('#phMsg').textContent = '서버 연결 기능을 붙이는 중입니다. (다음 단계)'; });
  }
  window.FXPhotos = { open };
})();
