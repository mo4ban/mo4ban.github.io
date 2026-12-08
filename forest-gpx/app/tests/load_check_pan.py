"""지도 불러오기 시험 (pytest 아님, 손으로 돌림): 지도를 이리저리 옮긴 것처럼 나무지도 칸 400개를 보냈다 1초 만에 버린 뒤
보관된 그림·새 칸·설정이 바로 오는지 잼.  사용: python tests/load_check_pan.py 8765(설치본) 또는 8799(개발)
1.9.0 은 여기서 60초 넘김(나무지도 안 뜸) → 1.9.1 부터 0초·1초. 지도 관련을 바꾸면 옛/새 코드에 같이 돌려 비교."""
import sys,time,threading,urllib.request,random
port=int(sys.argv[1]); H={"Referer":f"http://127.0.0.1:{port}/"}
def get(u,to):
    t=time.time()
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=H),timeout=to); r.read(); return r.status,round(time.time()-t,2)
    except Exception as e: return type(e).__name__,round(time.time()-t,2)
# 지도를 이리저리 옮김: 북쪽(대축척 빈 곳) 새 칸 400개를 보내고 1초 만에 버림
ths=[]
for i in range(400):
    z=random.choice([15,16]); x=(27990 if z==15 else 55980)+random.randint(0,60); y=(12590 if z==15 else 25180)+random.randint(0,40)
    th=threading.Thread(target=get,args=(f"http://127.0.0.1:{port}/api/fgis/tile/stand/{z}/{x}/{y}?v=4",1)); th.start(); ths.append(th)
for th in ths: th.join()
time.sleep(1)
print("saved tile", get(f"http://127.0.0.1:{port}/api/fgis/tile/stand/14/13987/6317?v=4",60))
print("new tile  ", get(f"http://127.0.0.1:{port}/api/fgis/tile/stand/15/{27960+random.randint(0,9)}/{12620+random.randint(0,9)}?v=4",60))
print("settings  ", get(f"http://127.0.0.1:{port}/api/settings",60))
