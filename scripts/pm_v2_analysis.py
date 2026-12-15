# -*- coding: utf-8 -*-
"""
PM 주차구역 사각지대 재분석 (v2) — 원 보고서와 같은 순서·같은 기준
1) 카카오 로컬 API 좌표(1차 + 재시도) 결합
2) DBSCAN(haversine, eps 30m, min_samples 10)으로 상습 견인 거점 도출
3) 거점 중심 → 가장 가까운 주차구역 거리(great-circle), 200m 기준 사각지대 판정
4) 민감도(반경·최소건수·기준거리, 근사 좌표 포함 여부), 견인 건수 가중
5) 신설 우선순위: 반경 200m 안 사각지대 견인을 가장 많이 새로 덮는 순서(탐욕적 최대 커버리지)
실행: 프로젝트 폴더에서  python scripts/pm_v2_analysis.py
"""
import json
import os
import re
import sys

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN

BASE = sys.argv[1] if len(sys.argv) > 1 else "."
IN = os.path.join(BASE, "data", "processed")
OUT = os.path.join(BASE, "results")
os.makedirs(OUT, exist_ok=True)
R = 6371008.8


def hav_m(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))


# ---------- 1. 좌표 결합 ----------
def load_towing():
    t = pd.read_csv(os.path.join(IN, "towing_geocoded_kakao.csv"))
    cache = json.load(open(os.path.join(IN, "kakao_cache.json"), encoding="utf-8"))
    retry = json.load(open(os.path.join(IN, "kakao_retry.json"), encoding="utf-8"))["towing"]
    t["coord_quality"] = np.where(t["lat"].notna(), "exact", "none")
    # 동 이름만 있는 주소(번지 없음)는 동 대표점이라 위치 정보가 없다 → 제외
    t.loc[t["match_type"] == "REGION", ["lat", "lon"]] = np.nan
    t.loc[t["match_type"] == "REGION", "coord_quality"] = "dong_only"
    for i in t.index[t["coord_quality"] == "none"]:
        q = t.at[i, "_query"]
        clean = re.sub(r"[^가-힣0-9\s\-]", "", q)          # '문정r동' 같은 오타 문자 제거
        c = cache.get(clean)
        if clean != q and c and c.get("status") == "ok":
            t.loc[i, ["lat", "lon"]] = c["lat"], c["lon"]
            t.at[i, "coord_quality"] = "exact"
            continue
        r = retry.get(q, {})
        if r.get("status") == "ok":
            t.loc[i, ["lat", "lon"]] = r["lat"], r["lon"]
            t.at[i, "coord_quality"] = "exact"
        elif r.get("status") == "approx":
            t.loc[i, ["lat", "lon"]] = r["lat"], r["lon"]
            t.at[i, "coord_quality"] = "approx_main_lot"
    return t


# 재시도 결과를 하나씩 확인해 판정한 주차구역 보정 (상세위치와 대조)
PARK_FIX_ACCEPT = {4, 101, 119, 121, 123, 129, 130, 187, 249, 292, 300, 318, 320}
PARK_FIX_PENDING = {9: "(구)경찰박물관 — 검색 결과가 현재 경찰박물관(행촌동)이라 옛 위치(신문로2가 58)와 다름",
                    209: "내방역 3번출구 — 검색 결과가 '3번출구 연습실'(방배동 2525)로 엉뚱한 장소"}
PARK_MANUAL = {   # kakao_fix.py 결과로 확인한 좌표 {순번: (lat, lon, 근거)}
    9: (37.5689816469659, 126.969645715545, "(구)경찰박물관 주소 새문안로 41(바로 옆 돈의문박물관마을과 일치)"),
    209: (37.4872584809399, 126.993735899209, "내방역 7호선 3번출구"),
}


def load_parking():
    p = pd.read_csv(os.path.join(IN, "parking_geocoded_kakao.csv"))
    retry = json.load(open(os.path.join(IN, "kakao_retry.json"), encoding="utf-8"))["parking"]
    p["coord_source"] = np.where(p["lat"].notna(), "address", "")
    for k, r in retry.items():
        n = int(k)
        i = p.index[p["순번"] == n][0]
        if n in PARK_FIX_ACCEPT and r.get("status") == "ok":
            p.loc[i, ["lat", "lon"]] = r["lat"], r["lon"]
            p.at[i, "coord_source"] = f"place:{r.get('place_name', '')}"
    for n, (la, lo, why) in PARK_MANUAL.items():
        i = p.index[p["순번"] == n][0]
        p.loc[i, ["lat", "lon"]] = la, lo
        p.at[i, "coord_source"] = f"manual:{why}"
    return p


# ---------- 2~3. DBSCAN + 최근접 거리 ----------
def hotspots(t, eps_m=30, min_s=10):
    pts = t[["lat", "lon"]].to_numpy()
    lab = DBSCAN(eps=eps_m / R, min_samples=min_s, algorithm="ball_tree",
                 metric="haversine").fit(np.radians(pts)).labels_
    d = t.assign(cluster=lab)
    d = d[d.cluster != -1]
    h = d.groupby("cluster").agg(lat=("lat", "mean"), lon=("lon", "mean"), n_tow=("lat", "size"),
                                 gu=("구정보", lambda s: s.mode().iat[0]),
                                 top_addr=("_query", lambda s: s.mode().iat[0])).reset_index()
    return h, lab


def nearest(h, p):
    pl, po = p["lat"].to_numpy(), p["lon"].to_numpy()
    D = hav_m(h["lat"].to_numpy()[:, None], h["lon"].to_numpy()[:, None], pl[None, :], po[None, :])
    j = D.argmin(1)
    h = h.copy()
    h["dist_to_parking"] = D[np.arange(len(h)), j]
    h["nearest_parking_no"] = p["순번"].to_numpy()[j]
    h["nearest_parking_place"] = p["상세위치"].to_numpy()[j]
    return h


def summary(h, thr=200):
    b = h["dist_to_parking"] >= thr
    return {"hotspots": len(h), "blind": int(b.sum()), "blind_pct": round(100 * b.mean(), 1),
            "mean_dist": round(h["dist_to_parking"].mean(), 1),
            "median_dist": round(h["dist_to_parking"].median(), 1),
            "tow_in_hotspots": int(h["n_tow"].sum()),
            "tow_in_blind": int(h.loc[b, "n_tow"].sum()),
            "tow_blind_pct": round(100 * h.loc[b, "n_tow"].sum() / h["n_tow"].sum(), 1)}


COVER_M = 200   # 새 주차구역이 덮는 반경 = 사각지대 판정 기준과 같은 200m


def new_site_priority(h, k_max=200):
    """사각지대 거점 중심을 후보지로 두고, 반경 200m 안의 사각지대 견인을
    가장 많이 새로 덮는 곳부터 하나씩 고른다(탐욕적 최대 커버리지).
    이미 앞에서 고른 곳이 덮은 견인은 다시 세지 않는다."""
    b = h[h["blind_spot"]].reset_index(drop=True)
    D = hav_m(b["lat"].to_numpy()[:, None], b["lon"].to_numpy()[:, None],
              b["lat"].to_numpy()[None, :], b["lon"].to_numpy()[None, :])
    C = D <= COVER_M
    w = b["n_tow"].to_numpy().astype(float)
    covered = np.zeros(len(b), bool)
    rows, total = [], w.sum()
    for k in range(1, min(k_max, len(b)) + 1):
        gain = C @ (w * ~covered)
        i = int(gain.argmax())
        if gain[i] <= 0:
            break
        newly = C[i] & ~covered
        covered |= C[i]
        r = b.iloc[i]
        rows.append({"rank": k, "hotspot_id": int(r["hotspot_id"]), "lat": r["lat"], "lon": r["lon"],
                     "gu": r["gu"], "top_addr": r["top_addr"], "n_tow_at_site": int(r["n_tow"]),
                     "dist_to_existing_parking": round(float(r["dist_to_parking"]), 1),
                     "new_tow_covered": int(gain[i]), "hotspots_covered_new": int(newly.sum()),
                     "cum_cover_pct": round(100 * w[covered].sum() / total, 1)})
    return pd.DataFrame(rows)


def main():
    t = load_towing()
    p = load_parking()
    tq = t["coord_quality"].value_counts().to_dict()
    exact = t[t["coord_quality"] == "exact"].copy()
    withapx = t[t["coord_quality"].isin(["exact", "approx_main_lot"])].copy()
    pk = p.dropna(subset=["lat", "lon"]).copy()

    h, lab = hotspots(exact)
    h = nearest(h, pk).sort_values("n_tow", ascending=False).reset_index(drop=True)
    h["blind_spot"] = h["dist_to_parking"] >= 200
    h.insert(0, "hotspot_id", np.arange(1, len(h) + 1))
    main_s = summary(h)

    # 민감도
    rows = []
    for eps in (10, 20, 30, 40, 50):
        for ms in (5, 10, 20):
            hh, _ = hotspots(exact, eps, ms)
            hh = nearest(hh, pk)
            s = summary(hh)
            rows.append({"eps_m": eps, "min_samples": ms, **s})
    sens = pd.DataFrame(rows)
    thr = pd.DataFrame([{"threshold_m": th, **summary(h, th)} for th in (100, 150, 200, 300, 400)])
    ha, _ = hotspots(withapx)
    apx_s = summary(nearest(ha, pk))
    pri = new_site_priority(h)
    cov = {int(k): float(pri.loc[pri["rank"] == k, "cum_cover_pct"].iat[0]) for k in (10, 30, 50, 100)}
    topn = h[h["blind_spot"]].sort_values("n_tow", ascending=False)
    cov_naive = {}
    for k in (10, 30, 50, 100):
        sel = topn.head(k)
        b = h[h["blind_spot"]]
        D = hav_m(sel["lat"].to_numpy()[:, None], sel["lon"].to_numpy()[:, None],
                  b["lat"].to_numpy()[None, :], b["lon"].to_numpy()[None, :])
        cov_naive[k] = round(100 * b["n_tow"].to_numpy()[(D <= COVER_M).any(0)].sum() / b["n_tow"].sum(), 1)
    pri.to_csv(os.path.join(OUT, "v2_new_site_priority.csv"), index=False, encoding="utf-8-sig")

    # 저장
    h.to_csv(os.path.join(OUT, "v2_hotspots.csv"), index=False, encoding="utf-8-sig")
    sens.to_csv(os.path.join(OUT, "v2_sensitivity_eps_minsamples.csv"), index=False, encoding="utf-8-sig")
    thr.to_csv(os.path.join(OUT, "v2_sensitivity_threshold.csv"), index=False, encoding="utf-8-sig")
    t.to_csv(os.path.join(IN, "towing_geocoded_v2.csv"), index=False, encoding="utf-8-sig")
    p.to_csv(os.path.join(IN, "parking_geocoded_v2.csv"), index=False, encoding="utf-8-sig")
    gu = h.groupby("gu").agg(hotspots=("hotspot_id", "size"), blind=("blind_spot", "sum"),
                             tow=("n_tow", "sum")).sort_values("tow", ascending=False)
    gu["parking_zones"] = pk.groupby(pk["시군구명"].str.strip()).size().reindex(gu.index).fillna(0).astype(int)
    gu.to_csv(os.path.join(OUT, "v2_by_gu.csv"), encoding="utf-8-sig")

    res = {"towing_rows": len(t), "towing_quality": tq,
           "towing_used_exact": len(exact), "unique_coords_exact": int(exact[["lat", "lon"]].drop_duplicates().shape[0]),
           "parking_total": len(p), "parking_used": len(pk),
           "parking_pending": {str(k): v for k, v in PARK_FIX_PENDING.items() if k not in PARK_MANUAL},
           "main": main_s, "with_approx": apx_s,
           "new_site_coverage_pct": cov, "naive_topN_coverage_pct": cov_naive,
           "noise_rows": int((lab == -1).sum())}
    json.dump(res, open(os.path.join(OUT, "v2_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    print(sens.to_string(index=False))
    print(thr.to_string(index=False))
    print(gu.to_string())
    print(h.head(15).to_string())


if __name__ == "__main__":
    main()
