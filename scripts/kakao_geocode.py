# -*- coding: utf-8 -*-
"""
카카오 로컬 API(주소 검색)로 견인·주차구역 주소를 위경도로 변환한다.

실행 위치: 프로젝트 폴더(첨단교통검지체계론_자료) 안에서
    python scripts/kakao_geocode.py
처음 실행하면 REST API 키를 물어본다(화면에 표시되지 않음).

- 같은 주소는 한 번만 호출한다(견인 고유 주소 약 1.8만 개 + 주차구역 329곳).
- 결과는 data/processed/kakao_cache.json 에 계속 저장되므로,
  중간에 끊겨도 다시 실행하면 이어서 진행한다.
- 출력: data/processed/towing_geocoded_kakao.csv, parking_geocoded_kakao.csv
"""
import json
import os
import sys
import time
from getpass import getpass

import pandas as pd
import requests

TOW_RAW = os.path.join("data", "raw", "서울특별시_전동킥보드_전체_견인_현황_2025.csv")
PARK_RAW = os.path.join("data", "raw", "서울시 전동킥보드 주차구역 현황.csv")
OUT_DIR = os.path.join("data", "processed")
CACHE = os.path.join(OUT_DIR, "kakao_cache.json")
URL = "https://dapi.kakao.com/v2/local/search/address.json"
SLEEP = 0.05          # 호출 간격(초). 429(호출 제한)가 나오면 자동으로 쉬었다가 다시 시도한다.
SAVE_EVERY = 1000     # 몇 건마다 캐시를 저장하고 진행 상황을 출력할지


def load_cache():
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_cache(cache):
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, CACHE)


def query(session, key, addr):
    """주소 1개를 조회해 결과 dict를 돌려준다. 할당량 초과 시 None."""
    for attempt in range(5):
        try:
            r = session.get(URL, params={"query": addr},
                            headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
        except requests.RequestException as e:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            docs = r.json().get("documents", [])
            if not docs:
                return {"status": "not_found"}
            d = docs[0]
            return {
                "status": "ok",
                "lat": float(d["y"]), "lon": float(d["x"]),
                "match_type": d.get("address_type", ""),   # REGION_ADDR(지번), ROAD_ADDR(도로명), REGION/ROAD(대표점)
                "matched": d.get("address_name", ""),
                "n_candidates": len(docs),
            }
        if r.status_code == 401:
            sys.exit("[중단] 키가 올바르지 않습니다(401). REST API 키와 카카오맵 사용 설정(ON)을 확인하세요.")
        if r.status_code == 403:
            sys.exit(f"[중단] 권한 오류(403): {r.text[:200]}\n카카오맵 [사용 설정] 상태가 ON인지 확인하세요.")
        if r.status_code == 429:
            print(f"[대기] 호출 제한(429): {r.text[:150]}")
            if "quota" in r.text.lower() or attempt >= 2:
                return None          # 일일 무료 쿼터 소진으로 보고 멈춘다
            time.sleep(10 * (attempt + 1))
            continue
        time.sleep(2 * (attempt + 1))
    return {"status": f"error_{r.status_code}"}


def geocode_all(addrs, key, cache):
    todo = [a for a in addrs if a not in cache]
    print(f"전체 고유 주소 {len(addrs):,}개 / 이미 완료 {len(addrs) - len(todo):,}개 / 남은 {len(todo):,}개")
    s = requests.Session()
    t0 = time.time()
    for i, a in enumerate(todo, 1):
        res = query(s, key, a)
        if res is None:
            save_cache(cache)
            sys.exit("[중단] 일일 무료 쿼터를 다 쓴 것으로 보입니다. 내일 다시 실행하면 이어서 진행합니다.")
        cache[a] = res
        if i % SAVE_EVERY == 0:
            save_cache(cache)
            el = time.time() - t0
            print(f"  {i:,}/{len(todo):,} 완료 · 경과 {el/60:.1f}분 · 남은 예상 {el/i*(len(todo)-i)/60:.1f}분")
        time.sleep(SLEEP)
    save_cache(cache)


def attach(df, addr_col, cache):
    rows = [cache.get(a, {"status": "missing"}) for a in df[addr_col]]
    df = df.copy()
    df["geo_status"] = [r.get("status") for r in rows]
    df["lat"] = [r.get("lat") for r in rows]
    df["lon"] = [r.get("lon") for r in rows]
    df["match_type"] = [r.get("match_type", "") for r in rows]
    df["matched_address"] = [r.get("matched", "") for r in rows]
    return df


def report(name, df):
    ok = df["lat"].notna()
    print(f"\n[{name}] {len(df):,}행 중 좌표 확보 {ok.sum():,}행 ({ok.mean():.1%})")
    print("  매칭 유형:", df.loc[ok, "match_type"].value_counts().to_dict())
    print("  고유 주소 수:", df["_query"].nunique(), "→ 고유 좌표 수:",
          df.loc[ok, ["lat", "lon"]].drop_duplicates().shape[0])


def main():
    if not (os.path.exists(TOW_RAW) and os.path.exists(PARK_RAW)):
        sys.exit("[중단] data/raw 폴더의 원본 파일을 찾지 못했습니다. 프로젝트 폴더 안에서 실행하세요.")
    os.makedirs(OUT_DIR, exist_ok=True)
    key = os.environ.get("KAKAO_REST_KEY") or getpass("카카오 REST API 키를 붙여넣고 Enter: ").strip()

    tow = pd.read_csv(TOW_RAW, encoding="utf-8-sig")
    park = pd.read_csv(PARK_RAW, encoding="cp949")
    tow["_query"] = tow["주소"].astype(str).str.strip()
    # 주차구역 주소에는 '서울특별시 ○○구'가 빠져 있어 붙여서 조회한다.
    park["_query"] = ("서울특별시 " + park["시군구명"].astype(str).str.strip() + " "
                      + park["주소"].astype(str).str.strip())

    cache = load_cache()
    addrs = list(dict.fromkeys(list(park["_query"]) + list(tow["_query"])))
    geocode_all(addrs, key, cache)

    tow_out = attach(tow, "_query", cache)
    park_out = attach(park, "_query", cache)
    report("견인", tow_out)
    report("주차구역", park_out)
    tow_out.to_csv(os.path.join(OUT_DIR, "towing_geocoded_kakao.csv"), index=False, encoding="utf-8-sig")
    park_out.to_csv(os.path.join(OUT_DIR, "parking_geocoded_kakao.csv"), index=False, encoding="utf-8-sig")

    miss = park_out[park_out["lat"].isna()]
    if len(miss):
        miss.to_csv(os.path.join(OUT_DIR, "parking_not_found.csv"), index=False, encoding="utf-8-sig")
        print(f"\n좌표를 못 찾은 주차구역 {len(miss)}곳 → parking_not_found.csv (직접 검색해 보정 필요)")
    print("\n완료: towing_geocoded_kakao.csv, parking_geocoded_kakao.csv")


if __name__ == "__main__":
    main()
