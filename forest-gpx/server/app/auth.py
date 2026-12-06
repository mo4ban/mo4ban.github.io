"""관리자·직원 계정 · 로그인 토큰 (준공사진 서버와 같은 방식)"""
import base64
import hashlib
import hmac
import secrets

from . import config
from .db import now

# scrypt: 비밀번호를 되돌릴 수 없게 저장 (표준 라이브러리)
_N, _R, _P = 2**14, 8, 1


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt$%s$%s" % (
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        want = base64.b64decode(dk_b64)
    except ValueError:
        return False
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return hmac.compare_digest(dk, want)


# 계정이 없을 때도 같은 시간이 걸리게 (계정 존재 여부를 알 수 없게)
_DUMMY = hash_password(secrets.token_hex(8))


def check_password_rules(pw: str) -> str | None:
    if len(pw) < 8:
        return "비밀번호는 8자 이상이어야 합니다"
    if pw.isdigit() or pw.isalpha():
        return "비밀번호에 숫자와 문자를 섞어 주세요"
    return None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_locked(db, username: str, ip: str = "") -> bool:
    """잠금은 '이 접속 위치(IP)에서 이 계정'과 '이 IP 전체'에만 걸림.
    다른 곳에서 일부러 비밀번호를 틀려도 실제 사용자는 잠기지 않음."""
    since = now() - config.LOCK_MINUTES * 60
    per_account = db.one(
        "SELECT COUNT(*) n FROM login_fails WHERE username=? AND ip=? AND at>?",
        (username, ip, since),
    )["n"]
    per_ip = db.one(
        "SELECT COUNT(*) n FROM login_fails WHERE ip=? AND at>?", (ip, since)
    )["n"]
    return per_account >= config.LOCK_FAILS or per_ip >= config.LOCK_FAILS_PER_IP


def login(db, username: str, password: str, device: str | None, ip: str = ""):
    """성공하면 (토큰, 사용자), 실패하면 (None, 이유)"""
    username = username.strip()
    if is_locked(db, username, ip):
        return None, f"로그인을 여러 번 실패해 {config.LOCK_MINUTES}분 동안 잠겼습니다"
    user = db.one("SELECT * FROM users WHERE username=?", (username,))
    ok = verify_password(password, user["pw_hash"] if user else _DUMMY)
    if not user or not ok or not user["active"]:
        db.x("INSERT INTO login_fails(username, ip, at) VALUES(?,?,?)",
             (username, ip, now()))
        if user and ok and not user["active"]:
            return None, "사용이 중지된 계정입니다. 관리자에게 문의하세요"
        return None, "아이디 또는 비밀번호가 틀렸습니다"
    db.x("DELETE FROM login_fails WHERE username=? AND ip=?", (username, ip))
    token = secrets.token_urlsafe(32)
    t = now()
    db.x(
        "INSERT INTO tokens(hash,user_id,device,created_at,expires_at,last_used) "
        "VALUES(?,?,?,?,?,?)",
        (_token_hash(token), user["id"], (device or "")[:80], t,
         t + config.TOKEN_DAYS * 86400, t),
    )
    return token, user


def user_for_token(db, token: str | None):
    if not token:
        return None
    h = _token_hash(token)
    row = db.one(
        "SELECT u.*, t.expires_at FROM tokens t JOIN users u ON u.id=t.user_id "
        "WHERE t.hash=?",
        (h,),
    )
    if not row or row["expires_at"] < now() or not row["active"]:
        return None
    # 쓰는 동안은 만료가 늦춰짐 (마지막 사용 후 TOKEN_DAYS일)
    t = now()
    db.x(
        "UPDATE tokens SET last_used=?, expires_at=? WHERE hash=?",
        (t, t + config.TOKEN_DAYS * 86400, h),
    )
    return row


def logout(db, token: str):
    db.x("DELETE FROM tokens WHERE hash=?", (_token_hash(token),))


def revoke_user_tokens(db, user_id: int):
    db.x("DELETE FROM tokens WHERE user_id=?", (user_id,))


def purge(db):
    """오래된 로그인 실패 기록 · 만료된 로그인 정리 (기록이 끝없이 쌓이지 않게)"""
    t = now()
    db.x("DELETE FROM login_fails WHERE at<?", (t - config.LOCK_MINUTES * 60,))
    db.x("DELETE FROM tokens WHERE expires_at<?", (t,))
