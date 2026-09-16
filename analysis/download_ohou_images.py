"""data/ohou_lighting_products_final.csv의 image_url로 상품 이미지 일괄 다운로드.

CSV에 image_url이 이미 있어서 Selenium 재크롤링(lazy-load 타이밍 버그 있음) 없이
requests로 바로 받는다. 이미 있는 파일은 건너뛴다(재실행 안전).
"""
from pathlib import Path

import pandas as pd
import requests

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
CSV_PATH = DATA_ROOT / "ohou_lighting_products_final.csv"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    ok, skipped, failed = 0, 0, []

    for _, row in df.iterrows():
        dest = DATA_ROOT.parent / row["image_path"]
        if dest.exists():
            skipped += 1
            continue

        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            resp = requests.get(row["image_url"], headers=HEADERS, timeout=10)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
            ok += 1
        except Exception as e:
            failed.append((row["product_id"], str(e)))

        if (ok + skipped) % 50 == 0:
            print(f"진행: 성공 {ok} / 건너뜀 {skipped} / 실패 {len(failed)}")

    print(f"\n완료: 성공 {ok} / 건너뜀(이미 존재) {skipped} / 실패 {len(failed)}")
    if failed:
        print("실패 목록:")
        for pid, err in failed:
            print(f"  #{pid}: {err}")


if __name__ == "__main__":
    main()
