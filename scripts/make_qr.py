# -*- coding: utf-8 -*-
"""GitHub Pages 지도 주소로 QR 코드를 만든다.
실행: 프로젝트 폴더에서  python scripts/make_qr.py [주소]
기본 주소: https://arcadefire123.github.io/pm_project/  (저장소 이름을 바꾸면 주소를 넣어 다시 실행)
필요 패키지: pip install "qrcode[pil]"
"""
import os
import sys

import qrcode

url = sys.argv[1] if len(sys.argv) > 1 else "https://arcadefire123.github.io/pm_project/"
q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=3)
q.add_data(url)
q.make(fit=True)
os.makedirs("assets", exist_ok=True)
q.make_image(fill_color="black", back_color="white").save(os.path.join("assets", "pm_qr_v2.png"))
print("저장: assets/pm_qr_v2.png →", url)
