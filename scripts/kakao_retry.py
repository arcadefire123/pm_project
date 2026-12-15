# -*- coding: utf-8 -*-
"""
1차 지오코딩(kakao_geocode.py)에서 좌표를 못 찾은 주소만 다시 시도한다.
- 견인: 고유 주소 108개 / 주차구역: 15곳 (호출 수 수백 건 이내, 1분 안쪽)
- 주소 표기 정리(띄어쓰기, 중복된 구 이름 등) → 다시 주소 검색
- 주차구역은 '상세위치'(예: 발산역 8번 출구)로 장소 검색
- 그래도 없으면 부번을 뗀 본번(예: 253-79 → 253)으로 찾되, 근사치로 표시한다

실행 위치: 프로젝트 폴더(첨단교통검지체계론_자료) 안에서
    python scripts/kakao_retry.py
결과: data/processed/kakao_retry.json  (이 파일과 화면 출력만 보내주면 된다)
"""
import json
import os
import re
import sys
import time
from getpass import getpass

import pandas as pd
import requests

OUT_DIR = os.path.join("data", "processed")
TOW = os.path.join(OUT_DIR, "towing_geocoded_kakao.csv")
PARK = os.path.join(OUT_DIR, "parking_geocoded_kakao.csv")
OUT = os.path.join(OUT_DIR, "kakao_retry.json")
ADDR_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KW_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"


def call(session, key, url, q):
    for attempt in range(4):
        try:
            r = session.get(url, params={"query": q},
                            headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            time.sleep(0.05)
            return r.json().get("documents", [])
        if r.status_code in (401, 403):
            sys.exit(f"[중단] {r.status_code}: {r.text[:200]}")
        time.sleep(5 * (attempt + 1))
    return []


def variants(q):
    """주소 표기만 정리한 변형들 (위치가 바뀌지 않는 정리만)."""
    out = []
    s = re.sub(r"\s+", " ", q).strip()
    s = re.sub(r"(\S+구) \1", r"\1", s)                 # '마포구 마포구' → '마포구'
    s = re.sub(r"(\S+로) (\d+가)", r"\1\2", s)          # '신문로 2가' → '신문로2가'
    s = re.sub(r"(\S+동)(\d)", r"\1 \2", s)             # '방배동149' → '방배동 149'
    s2 = re.sub(r" 산(\d)", r" 산 \1", s)               # '산2-1' → '산 2-1'
    for v in (s, s2):
        if v != q and v not in out:
            out.append(v)
    return out


def main_lot(q):
    m = re.match(r"^(.*\s)(산\s?)?(\d+)-\d+$", q.strip())
    return f"{m.group(1)}{m.group(2) or ''}{m.group(3)}" if m else None


def clean_place(s):
    s = str(s).strip()
    if len(s) % 2 == 0 and s[: len(s) // 2] == s[len(s) // 2:]:
        s = s[: len(s) // 2]                             # 같은 문구가 두 번 붙은 경우
    s = s.split("/")[0]
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\s*(앞|맞은편|인근|측면|뒤|옆)$", "", s.strip())
    return s.strip()


def doc_addr(d):
    return d.get("address_name", "")


def try_one(session, key, q, gu=None, place=None):
    # 1) 표기 정리 후 주소 검색
    for v in variants(q):
        docs = call(session, key, ADDR_URL, v)
        if docs:
            d = docs[0]
            return {"status": "ok", "method": "address_clean", "used_query": v,
                    "lat": float(d["y"]), "lon": float(d["x"]),
                    "matched": doc_addr(d), "match_type": d.get("address_type", "")}
    # 2) 주차구역: 상세위치로 장소 검색 (같은 구 안의 결과만 인정)
    if place:
        for pq in dict.fromkeys([f"{gu} {clean_place(place)}", f"{gu} {place}"]):
            docs = call(session, key, KW_URL, pq)
            docs = [d for d in docs if gu in d.get("address_name", "")]
            if docs:
                d = docs[0]
                return {"status": "ok", "method": "keyword_place", "used_query": pq,
                        "lat": float(d["y"]), "lon": float(d["x"]),
                        "matched": d.get("address_name", ""), "place_name": d.get("place_name", "")}
    # 3) 본번으로 근사 (부번 제거)
    ml = main_lot(re.sub(r"\s+", " ", q))
    if ml:
        docs = call(session, key, ADDR_URL, ml)
        if docs:
            d = docs[0]
            return {"status": "approx", "method": "main_lot", "used_query": ml,
                    "lat": float(d["y"]), "lon": float(d["x"]),
                    "matched": doc_addr(d), "match_type": d.get("address_type", "")}
    return {"status": "not_found"}


def main():
    if not (os.path.exists(TOW) and os.path.exists(PARK)):
        sys.exit("[중단] data/processed 에 1차 결과 CSV가 없습니다. 프로젝트 폴더 안에서 실행하세요.")
    key = os.environ.get("KAKAO_REST_KEY") or getpass("카카오 REST API 키를 붙여넣고 Enter: ").strip()
    tow = pd.read_csv(TOW)
    park = pd.read_csv(PARK)
    s = requests.Session()
    res = {"towing": {}, "parking": {}}

    tq = tow.loc[tow["lat"].isna(), "_query"].dropna().unique().tolist()
    print(f"견인 재시도 대상 고유 주소 {len(tq)}개")
    for i, q in enumerate(tq, 1):
        res["towing"][q] = try_one(s, key, q)
        if i % 20 == 0:
            print(f"  {i}/{len(tq)}")

    pm = park[park["lat"].isna()]
    print(f"주차구역 재시도 대상 {len(pm)}곳")
    for _, r in pm.iterrows():
        res["parking"][str(r["순번"])] = {"query": r["_query"], "place": r["상세위치"],
                                         **try_one(s, key, r["_query"], gu=str(r["시군구명"]).strip(),
                                                   place=r["상세위치"])}

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)

    def summ(d):
        st = pd.Series([v["status"] + ("/" + v.get("method", "") if v.get("method") else "") for v in d.values()])
        return st.value_counts().to_dict()
    print("\n[견인]", summ(res["towing"]))
    print("[주차구역]", summ(res["parking"]))
    print("\n주차구역 결과:")
    for k, v in res["parking"].items():
        print(f"  {k:>4} | {v['place']} → {v.get('method', '-')} | {v.get('place_name', v.get('matched', ''))}")
    print(f"\n완료: {OUT}")


if __name__ == "__main__":
    main()
