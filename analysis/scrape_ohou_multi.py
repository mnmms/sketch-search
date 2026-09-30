"""오늘의집 카테고리 페이지 여러 개를 스크래핑해서 ohou_lighting_products_final.csv에 병합.

scrape_ohou_category.py(프로토타입, 카테고리 1개 고정, 고정 스크롤 횟수라 lazy-load
일부 놓치는 버그 있음)를 대체: 카테고리 여러 개 받고, article 개수가 더 안 늘어날
때까지 스크롤(고정 횟수 대신 안정화 감지)한 뒤 상품 정보(가격/브랜드 포함)를 뽑는다.
이미 CSV에 있는 product_id는 건너뛰고, 새로 찾은 것만 추가 + 이미지 다운로드.
"""
import os
import re
import time
from pathlib import Path

import pandas as pd
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
CSV_PATH = DATA_ROOT / "ohou_lighting_products_final.csv"
IMAGE_DIR = DATA_ROOT / "ohou_lighting_images"
HEADERS = {"User-Agent": "Mozilla/5.0"}

CATEGORY_URLS = [
    "https://ohou.se/store/category?category_id=28060000",
    "https://ohou.se/store/category?category_id=28120000",
]


def build_driver(headless: bool = False) -> webdriver.Chrome:
    """headless=True는 서버 워커(backend/worker/catalog_sync.py)용. Docker에선 CHROME_BIN/CHROMEDRIVER로
    apt 설치한 chromium을 지정(Dockerfile.worker), 로컬에선 selenium-manager가 알아서 찾음."""
    options = Options()
    if headless:
        options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
    if os.environ.get("CHROME_BIN"):
        options.binary_location = os.environ["CHROME_BIN"]
    options.add_argument("--window-size=1400,2000")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
    service = Service(os.environ["CHROMEDRIVER"]) if os.environ.get("CHROMEDRIVER") else None
    driver = webdriver.Chrome(options=options, service=service)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
    )
    return driver


def parse_price(article) -> int | None:
    spans = article.find_elements(By.CSS_SELECTOR, ".price span")  # [할인율%, 가격] 또는 [가격] -- 마지막이 가격
    if not spans:
        return None
    digits = re.sub(r"[^\d]", "", spans[-1].text)
    return int(digits) if digits else None


def extract_image_url(img) -> str | None:
    """src/srcset 중 실제 CDN 주소(lazy-load placeholder인 data:... 제외)를 768px 버전으로 정규화.
    category_collect.js와 같은 형식(`?w=768&h=768&c=c&q=50`)이라 기존 CSV와도 일치.
    둘 다 placeholder면 None(호출부에서 건너뜀).
    """
    for cand in ((img.get_attribute("srcset") or "").split(",")[0].strip().split(" ")[0], img.get_attribute("src")):
        if cand and not cand.startswith("data:") and "ohousecdn.com" in cand:
            return cand.split("?")[0] + "?w=768&h=768&c=c&q=50"
    return None


def extract_article(art) -> dict | None:
    try:
        link_el = art.find_elements(By.CSS_SELECTOR, "a[href*='/goods/']")
        href = link_el[0].get_attribute("href") if link_el else None
        m = re.search(r"/goods/(\d+)", href or "")
        if not m:
            return None
        product_id = int(m.group(1))

        # 2026-09 마크업 변경: img.thumbnail-image 없어짐, 썸네일 안에 배지 이미지(thumbnail_badges)가 섞임 ->
        # 상품 사진(/uploads/productions/)만 고름
        imgs = art.find_elements(By.CSS_SELECTOR, ".product-thumbnail img[src*='/uploads/productions/']")
        image_url = extract_image_url(imgs[0]) if imgs else None
        if image_url is None:
            return None

        name_el = art.find_elements(By.CSS_SELECTOR, ".product-name")
        brand_el = art.find_elements(By.CSS_SELECTOR, ".product-brand")

        return {
            "product_id": product_id,
            "name": name_el[0].text if name_el else "",
            "brand": brand_el[0].text if brand_el else "",
            "price": parse_price(art),
            "link": f"https://store.ohou.se/goods/{product_id}",
            "image_url": image_url,
            "image_path": f"data/ohou_lighting_images/{product_id}.jpg",
        }
    except Exception:
        return None


def collect_category(driver, url: str, known_ids: set[int], target_new: int = 100,
                      max_rounds: int = 400, stable_rounds: int = 20, pause: float = 1.0, step: int = 700) -> list[dict]:
    """작은 보폭으로 스크롤하며 매 단계마다 즉시 카드를 추출해 누적.

    이 카테고리 목록은 가상 스크롤(virtualized list)이라 스크롤이 진행되면
    위쪽에서 사라진 카드는 DOM에서 아예 제거된다. 끝까지 스크롤한 다음
    한 번에 읽으면(기존 방식) 마지막 화면에 남은 ~30개만 잡히고 그 전에
    지나간 카드는 전부 유실됨 -> 매 스크롤 단계마다 그 순간 보이는 카드를
    바로 추출해 product_id 기준으로 누적(dict)해야 누락이 없다.

    카테고리 전체(수천~수만 개)를 다 긁는 건 스코프 밖이라 target_new에서 멈춘다.
    """
    driver.get(url)
    time.sleep(3)

    collected: dict[int, dict] = {}
    stable = 0
    last_new_count = -1
    for _ in range(max_rounds):
        for art in driver.find_elements(By.CSS_SELECTOR, "article"):
            row = extract_article(art)
            if row:
                collected[row["product_id"]] = row

        new_count = len(set(collected) - known_ids)
        if new_count >= target_new:
            break
        if new_count == last_new_count:
            stable += 1
            if stable >= stable_rounds:
                break  # 몇 스텝째 신규가 안 늘어남(카테고리 끝 또는 로딩 정체)
        else:
            stable = 0
        last_new_count = new_count

        driver.execute_script(f"window.scrollBy(0, {step});")
        time.sleep(pause)

    print(f"[{url}] 누적 수집 {len(collected)}개 (신규 {new_count})")
    return list(collected.values())


def download_image(image_url: str, dest: Path) -> bool:
    try:
        resp = requests.get(image_url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
        return True
    except Exception as e:
        print(f"  다운로드 실패 {dest.name}: {e}")
        return False


TARGET_NEW_PER_CATEGORY = 100


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    known_ids = set(df["product_id"])
    broken_ids = set(df.loc[df["image_url"].str.startswith("data:"), "product_id"])

    driver = build_driver()
    all_scraped = []   # placeholder 복구 매칭용 (카테고리별 100개 상한과 무관하게 전체 보관)
    new_rows = []       # 실제로 CSV에 추가할, 카테고리당 최대 100개로 자른 신규 행
    seen_so_far = set(known_ids)
    try:
        for url in CATEGORY_URLS:
            rows = collect_category(driver, url, seen_so_far, TARGET_NEW_PER_CATEGORY)
            all_scraped.extend(rows)

            new_here, seen_here = [], set()
            for row in rows:
                pid = row["product_id"]
                if pid in seen_so_far or pid in seen_here:
                    continue
                seen_here.add(pid)
                new_here.append(row)
                if len(new_here) >= TARGET_NEW_PER_CATEGORY:
                    break

            print(f"[{url}] 신규 {len(new_here)}개 (목표 {TARGET_NEW_PER_CATEGORY})")
            seen_so_far.update(r["product_id"] for r in new_here)
            new_rows.extend(new_here)
    finally:
        driver.quit()

    by_id = {row["product_id"]: row for row in all_scraped}

    # 이전 실행에서 placeholder(data:...)로 저장된 행 복구
    repaired = 0
    for pid in broken_ids:
        row = by_id.get(pid)
        if row is None:
            continue
        df.loc[df["product_id"] == pid, "image_url"] = row["image_url"]
        repaired += 1
    if repaired:
        df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
        print(f"기존 placeholder {repaired}/{len(broken_ids)}건 복구")

    print(f"\n신규 {len(new_rows)}개 (기존 {len(known_ids)}개와 중복 제외)")

    # 복구된 행 + 신규 행 둘 다 다운로드 대상
    to_download = [df.loc[df["product_id"] == pid].iloc[0].to_dict()
                   for pid in broken_ids if pid in by_id] + new_rows

    ok = 0
    for row in to_download:
        dest = DATA_ROOT.parent / row["image_path"]
        if download_image(row["image_url"], dest):
            ok += 1

    if new_rows:
        merged = pd.concat([df, pd.DataFrame(new_rows)], ignore_index=True)
        merged.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")

    print(f"완료: 신규 {len(new_rows)}개 + 복구 {repaired}개, 이미지 다운로드 성공 {ok}/{len(to_download)}, "
          f"CSV 총 {len(known_ids) + len(new_rows)}개")


if __name__ == "__main__":
    main()
