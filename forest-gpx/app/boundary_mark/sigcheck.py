"""업데이트 설치 파일 서명 확인 (Ed25519, RFC 8032).

빌드(GitHub Actions)가 설치 파일의 SHA-256 에 비밀 키로 서명해 `<설치파일>.sig` 를 함께 올리고,
프로그램은 아래 공개 키로 확인한 뒤에만 설치 파일을 실행한다.
→ 누가 GitHub 릴리스의 설치 파일만 바꿔치기해도(토큰 유출 등) 서명이 안 맞아 설치하지 않는다.

비밀 키는 저장소에 없다: GitHub 비밀값 UPDATE_SIGN_KEY (32바이트 hex) 와 사용자가 따로 보관한 사본뿐.
추가 라이브러리 없이 쓰려고 RFC 8032 참고 구현을 그대로 옮김 (파일 하나 확인에 수십 ms).

명령: python -m boundary_mark.sigcheck sign <파일>      (환경변수 UPDATE_SIGN_KEY 필요) → <파일>.sig
      python -m boundary_mark.sigcheck verify <파일> [<서명파일>]
      python -m boundary_mark.sigcheck newkey            → 새 비밀 키·공개 키 출력
"""
from __future__ import annotations

import hashlib
import os
import sys

# 업데이트 서명 공개 키 (hex). 비밀 키를 바꾸면 여기도 바꿔야 하고, 예전 프로그램은 새 키로 서명한 업데이트를 받지 못함
PUBLIC_KEY = "8219f74e5d184e6ad2608353185c6051694fb6fbda9072daa9a9ab63d8885c66"

# ---------- Ed25519 (RFC 8032 5.1 참고 구현) ----------
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _H(m: bytes) -> bytes:
    return hashlib.sha512(m).digest()


def _add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % _p, (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C, D = 2 * P[3] * Q[3] * _d % _p, 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s: int, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _eq(P, Q) -> bool:
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _xrecover(y: int, sign: int):
    if y >= _p:
        return None
    x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _I % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


_gy = 4 * pow(5, _p - 2, _p) % _p
_G = (_xrecover(_gy, 0), _gy, 1, _xrecover(_gy, 0) * _gy % _p)


def _compress(P) -> bytes:
    zi = pow(P[2], _p - 2, _p)
    x, y = P[0] * zi % _p, P[1] * zi % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _xrecover(y, sign)
    return None if x is None else (x, y, 1, x * y % _p)


def _secret_expand(secret: bytes):
    if len(secret) != 32:
        raise ValueError("비밀 키는 32바이트")
    h = _H(secret)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(secret: bytes) -> bytes:
    return _compress(_mul(_secret_expand(secret)[0], _G))


def sign(secret: bytes, msg: bytes) -> bytes:
    a, prefix = _secret_expand(secret)
    A = _compress(_mul(a, _G))
    r = int.from_bytes(_H(prefix + msg), "little") % _L
    Rs = _compress(_mul(r, _G))
    h = int.from_bytes(_H(Rs + A + msg), "little") % _L
    return Rs + int.to_bytes((r + h * a) % _L, 32, "little")


def verify(public: bytes, msg: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    A = _decompress(public)
    R = _decompress(signature[:32])
    if A is None or R is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    h = int.from_bytes(_H(signature[:32] + public + msg), "little") % _L
    return _eq(_mul(s, _G), _add(R, _mul(h, A)))


# ---------- 설치 파일 ----------
def file_digest(path) -> bytes:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.digest()


def _msg(digest: bytes) -> bytes:
    return b"forest-suite-update-v1:" + digest  # 다른 용도 서명과 섞이지 않게 머리말


def sign_file(path, secret_hex: str) -> str:
    """서명(hex 128자)"""
    return sign(bytes.fromhex(secret_hex.strip()), _msg(file_digest(path))).hex()


def verify_file(path, sig_text: str, public_hex: str | None = None) -> bool:
    pub = (public_hex or PUBLIC_KEY).strip()
    try:
        sig = bytes.fromhex((sig_text or "").strip().split()[0])
        key = bytes.fromhex(pub)
    except (ValueError, IndexError):
        return False
    return verify(key, _msg(file_digest(path)), sig)


def main(argv: list[str]) -> int:
    if argv[:1] == ["newkey"]:
        sk = os.urandom(32)
        print("비밀 키 (UPDATE_SIGN_KEY):", sk.hex())
        print("공개 키 (PUBLIC_KEY):     ", public_key(sk).hex())
        return 0
    if len(argv) >= 2 and argv[0] == "sign":
        key = os.environ.get("UPDATE_SIGN_KEY", "")
        if len(key.strip()) != 64:
            print("UPDATE_SIGN_KEY 가 없습니다 — 서명하지 않은 설치 파일은 올리지 않습니다", file=sys.stderr)
            return 2
        sig = sign_file(argv[1], key)
        if not verify_file(argv[1], sig):
            print("서명이 프로그램에 든 공개 키와 맞지 않습니다 (키를 바꿨으면 PUBLIC_KEY 도 바꾸세요)", file=sys.stderr)
            return 3
        with open(argv[1] + ".sig", "w", encoding="ascii") as f:
            f.write(sig + "\n")
        print("서명:", argv[1] + ".sig")
        return 0
    if len(argv) >= 2 and argv[0] == "verify":
        sp = argv[2] if len(argv) > 2 else argv[1] + ".sig"
        with open(sp, encoding="ascii") as f:
            ok = verify_file(argv[1], f.read())
        print("서명 맞음" if ok else "서명 틀림")
        return 0 if ok else 1
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
