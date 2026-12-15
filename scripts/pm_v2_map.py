# -*- coding: utf-8 -*-
"""v2 인터랙티브 지도: 견인 히트맵 + 주차구역 + 상습 견인 거점(사각지대/커버) + 신설 우선 후보(별)
실행: 프로젝트 폴더에서  python scripts/pm_v2_map.py   (pm_v2_analysis.py 실행 후)
결과: results/pm_parking_blindspot_map_v2.html
"""
import os
import sys

import folium
import pandas as pd
from folium.plugins import HeatMap

BASE = sys.argv[1] if len(sys.argv) > 1 else "."
IN = os.path.join(BASE, "data", "processed")
OUT = os.path.join(BASE, "results")
TOP_N = 30          # 커버리지 순서 상위 N곳을 '신설 우선 후보'(별)로 표시

t = pd.read_csv(os.path.join(IN, "towing_geocoded_v2.csv"))
t = t[t["coord_quality"] == "exact"]
p = pd.read_csv(os.path.join(IN, "parking_geocoded_v2.csv")).dropna(subset=["lat", "lon"])
h = pd.read_csv(os.path.join(OUT, "v2_hotspots.csv"))

# 배경지도
# - OpenStreetMap: 확대해도 상세 지도가 나오지만, 파일을 더블클릭해 열면(file://) 사용 정책상 'Access blocked'로 막힘
#   → GitHub Pages 같은 인터넷 주소로 열 때 기본 배경으로 사용
# - Esri: 파일로 열어도 되지만 한국은 줌 14부터 'Map data not yet available' → 줌 13 타일을 확대해 보여줌
#   → 파일로 열 때 자동으로 이 배경으로 바꿈(아래 스크립트)
m = folium.Map(location=[37.53, 126.99], zoom_start=12, tiles=None, control_scale=True, max_zoom=18)
osm = folium.TileLayer("OpenStreetMap", name="상세 지도(OpenStreetMap)", max_zoom=19)
osm.add_to(m)
esri = folium.TileLayer(
    tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    attr="Tiles &copy; Esri", name="일반 지도(Esri)", max_native_zoom=13, max_zoom=19, show=False)
esri.add_to(m)

# (A) 견인 밀집도 히트맵 — 같은 좌표는 건수로 가중
w = t.groupby(["lat", "lon"]).size().reset_index(name="n")
HeatMap(w[["lat", "lon", "n"]].values.tolist(), name="견인 밀집도(2025, 64,420건)",
        radius=9, blur=12, min_opacity=0.25, max_zoom=15).add_to(m)

# (B) 기존 주차구역
fg_p = folium.FeatureGroup(name=f"기존 PM 주차구역 ({len(p)}곳)")
for _, r in p.iterrows():
    folium.CircleMarker([r["lat"], r["lon"]], radius=4, color="#1f5fd1", weight=1.5, fill=True,
                        fill_color="#4f8ff7", fill_opacity=0.9,
                        tooltip=f"주차구역 {r['순번']}번 · {r['시군구명']} {r['상세위치']}").add_to(fg_p)
    folium.Circle([r["lat"], r["lon"]], radius=200, color="#4f8ff7", weight=0.6, fill=True,
                  fill_opacity=0.04).add_to(fg_p)
fg_p.add_to(m)


def size(n):
    return max(3, min(14, 2.5 + n ** 0.5 * 0.6))


# (C) 상습 견인 거점
fg_b = folium.FeatureGroup(name=f"사각지대 거점: 200m 안에 주차구역 없음 ({int(h['blind_spot'].sum())}곳)")
fg_c = folium.FeatureGroup(name=f"커버 거점: 200m 안에 주차구역 있음 ({int((~h['blind_spot']).sum())}곳)", show=False)
for _, r in h.iterrows():
    tip = (f"거점 {r['hotspot_id']}위 · {r['gu']} · 연 {r['n_tow']}건 견인<br>"
           f"대표 주소: {r['top_addr'].replace('서울특별시 ', '')}<br>"
           f"가장 가까운 주차구역: {r['nearest_parking_place']} ({r['dist_to_parking']:.0f}m)")
    col = "#d62728" if r["blind_spot"] else "#7f7f7f"
    folium.CircleMarker([r["lat"], r["lon"]], radius=size(r["n_tow"]), color=col, weight=1, fill=True,
                        fill_color=col, fill_opacity=0.65, tooltip=tip).add_to(fg_b if r["blind_spot"] else fg_c)
fg_b.add_to(m)
fg_c.add_to(m)

# (D) 신설 우선 후보: 반경 200m 안 사각지대 견인을 가장 많이 새로 덮는 순서로 고른 상위 N곳
pri = pd.read_csv(os.path.join(OUT, "v2_new_site_priority.csv")).head(TOP_N)
cov_n = pri["cum_cover_pct"].iat[-1]
fg_s = folium.FeatureGroup(name=f"신설 우선 후보 {TOP_N}곳 (★): 사각지대 견인 {cov_n}% 해소")
for _, r in pri.iterrows():
    folium.Circle([r["lat"], r["lon"]], radius=200, color="#d62728", weight=1, dash_array="4",
                  fill=False).add_to(fg_s)
    folium.Marker([r["lat"], r["lon"]], icon=folium.Icon(color="red", icon="star"),
                  tooltip=(f"★ 신설 후보 {int(r['rank'])}순위 · {r['gu']}<br>"
                           f"{r['top_addr'].replace('서울특별시 ', '')}<br>"
                           f"반경 200m 안 사각지대 견인 {int(r['new_tow_covered'])}건 새로 해소 "
                           f"(누적 {r['cum_cover_pct']}%)<br>"
                           f"현재 가장 가까운 주차구역까지 {r['dist_to_existing_parking']:.0f}m")).add_to(fg_s)
fg_s.add_to(m)

folium.LayerControl(collapsed=False).add_to(m)

# 파일로 열었을 때(file://)는 OpenStreetMap이 막히므로 Esri 배경으로 자동 전환
switch = f"""
<script>
window.addEventListener('load', function () {{
  if (location.protocol === 'file:') {{
    {m.get_name()}.removeLayer({osm.get_name()});
    {esri.get_name()}.addTo({m.get_name()});
  }}
}});
</script>"""
m.get_root().html.add_child(folium.Element(switch))

legend = f"""
<div style="position:fixed; bottom:18px; left:12px; z-index:9999; background:rgba(255,255,255,.95);
 padding:10px 12px; border-radius:8px; box-shadow:0 1px 6px rgba(0,0,0,.25);
 font:12px/1.5 'Malgun Gothic','Apple SD Gothic Neo',sans-serif; max-width:300px">
<b style="font-size:13px">서울 전동킥보드 견인 vs 주차구역 (2025)</b><br>
<span style="color:#1f5fd1">●</span> 기존 주차구역(옅은 원 = 반경 200m)<br>
<span style="color:#d62728">●</span> 사각지대 거점: 200m 안에 주차구역 없음<br>
<span style="color:#7f7f7f">●</span> 커버 거점(레이어에서 켜기)<br>
★ 신설 우선 후보 {TOP_N}곳(점선 = 반경 200m): 사각지대 견인 {cov_n}% 해소<br>
<span style="color:#555">거점 = 반경 30m 안 연 10건 이상 견인(DBSCAN), 원 크기 = 견인 건수<br>
자료: 서울열린데이터광장 · 좌표: 카카오 로컬 API</span>
</div>"""
m.get_root().html.add_child(folium.Element(legend))
m.get_root().header.add_child(folium.Element(
    '<meta name="viewport" content="width=device-width, initial-scale=1"><title>PM 주차구역 사각지대 지도 v2</title>'))

os.makedirs(OUT, exist_ok=True)
path = os.path.join(OUT, "pm_parking_blindspot_map_v2.html")
m.save(path)
print("저장:", path, f"{os.path.getsize(path)/1e6:.1f}MB")
