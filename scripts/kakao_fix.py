# -*- coding: utf-8 -*-
"""주차구역 2곳(9번 (구)경찰박물관, 209번 내방역 3번출구) 위치 확인용 — 10건 남짓 호출, 몇 초면 끝남
실행: 프로젝트 폴더에서  python scripts/kakao_fix.py
결과: data/processed/kakao_fix.json + 화면 출력
"""
import json
import os
from getpass import getpass

import requests

QUERIES = [
    ("address", "서울 종로구 새문안로 41"),
    ("address", "서울 종로구 신문로2가 58-1"),
    ("keyword", "종로구 (구)경찰박물관"),
    ("keyword", "종로구 돈의문박물관마을"),
    ("keyword", "내방역 7호선 3번출구"),
    ("keyword", "서초구 내방역 3번출구"),
    ("keyword", "내방역"),
]
URL = {"address": "https://dapi.kakao.com/v2/local/search/address.json",
       "keyword": "https://dapi.kakao.com/v2/local/search/keyword.json"}

key = os.environ.get("KAKAO_REST_KEY") or getpass("카카오 REST API 키를 붙여넣고 Enter: ").strip()
out = []
for kind, q in QUERIES:
    r = requests.get(URL[kind], params={"query": q}, headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    docs = r.json().get("documents", [])[:3] if r.status_code == 200 else []
    print(f"\n[{kind}] {q}  (status {r.status_code})")
    for d in docs:
        print(f"   - {d.get('place_name', '')} | {d.get('address_name', '')} | {d.get('road_address_name', '') or ''} | {d['y']}, {d['x']}")
    out.append({"kind": kind, "query": q, "docs": [{k: d.get(k) for k in
               ("place_name", "address_name", "road_address_name", "y", "x")} for d in docs]})
with open(os.path.join("data", "processed", "kakao_fix.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("\n완료: data/processed/kakao_fix.json")
