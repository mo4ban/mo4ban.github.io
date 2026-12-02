"""exe 진입점: 로컬 서버를 띄우고 브라우저를 연다. 포트가 사용 중이면 다음 포트를 쓴다."""
import os
import socket
import sys

from boundary_mark.server import main


def free_port(start: int = 8765) -> int:
    for p in range(start, start + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


if __name__ == "__main__":
    try:
        main(free_port(), os.environ.get("BOUNDARY_MARK_NO_BROWSER") != "1")
    except Exception as e:  # 창이 바로 닫히지 않도록 오류를 보여주고 기다린다
        print("실행 중 오류:", e)
        input("엔터를 누르면 닫힙니다.")
        sys.exit(1)
