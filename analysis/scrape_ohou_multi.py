"""오늘의집 카테고리 페이지 여러 개를 스크래핑해서 ohou_lighting_products_final.csv에 병합.

scrape_ohou_category.py(프로토타입, 카테고리 1개 고정, 고정 스크롤 횟수라 lazy-load
일부 놓치는 버그 있음)를 대체: 카테고리 여러 개 받고, article 개수가 더 안 늘어날
때까지 스크롤(고정 횟수 대신 안정화 감지)한 뒤 상품 정보(가격/브랜드 포함)를 뽑는다.
이미 CSV에 있는 product_id는 건너뛰고, 새로 찾은 것만 추가 + 이미지 다운로드.
"""
import re
import time
from pathlib import Path

import pandas as pd
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
CSV_PATH = DATA_ROOT / "ohou_lighting_products_final.csv"
IMAGE_DIR = DATA_ROOT / "ohou_lighting_images"
HEADERS = {"User-Agent": "Mozilla/5.0"}

CATEGORY_URLS = [
    "https://ohou.se/store/category?category_id=28060000",
    "https://ohou.se/store/category?category_id=28120000",
]


def build_driver() -> webdriver.Chrome:
    options = Options()
    options.add_argument("--window-size=1400,2000")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
    driver = webdriver.Chrome(options=options)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
    )
    return driver


def scroll_until_stable(driver, max_rounds: int = 60, stable_rounds: int = 3, pause: float = 1.0, step: int = 900) -> None:
    """article 개수가 stable_rounds번 연속 안 늘어날 때까지, 작은 보폭으로 스크롤.

    기존 프로토타입 버그 2개 수정: (1) 고정 8회 스크롤 -> 안정화 감지,
    (2) 한 번에 scrollHeight만큼 크게 점프하면 방금 나타난 카드 이미지가
    lazy-load될 시간(뷰포트에 머무는 시간) 없이 바로 다음 배치로 넘어가버려서
    src가 placeholder(data:image/png;base64...)로 남는 문제 -> 보폭을 좁혀서
    각 카드가 뷰포트에 머무는 시간을 확보.
    """
    stable = 0
    last_count = -1
    for _ in range(max_rounds):
        driver.execute_script(f"window.scrollBy(0, {step});")
        time.sleep(pause)
        count = len(driver.find_elements(By.CSS_SELECTOR, "article"))
        if count == last_count:
            stable += 1
            if stable >= stable_rounds:
                break
        else:
            stable = 0
        last_count = count

    # 마지막으로 나타난 카드들이 이미지 로드를 마칠 시간을 한 번 더 확보
    time.sleep(pause * 2)


def parse_price(article) -> int | None:
    spans = article.find_elements(By.CSS_SELECTOR, ".price > span")
    if not spans:
        return None
    digits = re.sub(r"[^\d]", "", spans[-1].text)
    return int(digits) if digits else None


def extract_image_url(img) -> str | None:
    """srcset을 우선 사용 -- lazy-load 안 끝난 카드는 src가 1x1 placeholder(data:...)로 남아있는데,
    srcset은 그보다 먼저(혹은 같이) 채워지는 경우가 많아 placeholder를 덜 잡는다.
    둘 다 placeholder면 None(호출부에서 건너뜀).
    """
    srcset = img.get_attribute("srcset")
    if srcset:
        first_url = srcset.split(",")[0].strip().split(" ")[0]
        if first_url and not first_url.startswith("data:"):
            return first_url.replace("w=256&h=256", "w=768&h=768").replace("w=384&h=384", "w=768&h=768")

    src = img.get_attribute("src")
    if src and not src.startswith("data:"):
        return src.replace("w=256&h=256", "w=768&h=768")
    return None


def collect_category(driver, url: str) -> list[dict]:
    driver.get(url)
    time.sleep(3)
    scroll_until_stable(driver)

    articles = driver.find_elements(By.CSS_SELECTOR, "article")
    print(f"[{url}] article 요소 수: {len(articles)}")

    results = []
    for art in articles:
        try:
            link_el = art.find_elements(By.CSS_SELECTOR, "a[href*='/goods/']")
            href = link_el[0].get_attribute("href") if link_el else None
            m = re.search(r"/goods/(\d+)", href or "")
            if not m:
                continue
            product_id = int(m.group(1))

            img = art.find_element(By.CSS_SELECTOR, "img.thumbnail-image")
            image_url = extract_image_url(img)
            if image_url is None:
                continue

            name_el = art.find_elements(By.CSS_SELECTOR, ".product-name")
            brand_el = art.find_elements(By.CSS_SELECTOR, ".product-brand")

            results.append({
                "product_id": product_id,
                "name": name_el[0].text if name_el else "",
                "brand": brand_el[0].text if brand_el else "",
                "price": parse_price(art),
                "link": f"https://store.ohou.se/goods/{product_id}",
                "image_url": image_url,
                "image_path": f"data/ohou_lighting_images/{product_id}.jpg",
            })
        except Exception:
            continue
    return results


def download_image(image_url: str, dest: Path) -> bool:
    try:
        resp = requests.get(image_url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
        return True
    except Exception as e:
        print(f"  다운로드 실패 {dest.name}: {e}")
        return False


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    known_ids = set(df["product_id"])
    broken_ids = set(df.loc[df["image_url"].str.startswith("data:"), "product_id"])

    driver = build_driver()
    try:
        collected = []
        for url in CATEGORY_URLS:
            collected.extend(collect_category(driver, url))
    finally:
        driver.quit()

    by_id = {row["product_id"]: row for row in collected}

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

    seen = set()
    new_rows = []
    for row in collected:
        pid = row["product_id"]
        if pid in known_ids or pid in seen:
            continue
        seen.add(pid)
        new_rows.append(row)

    print(f"\n수집 {len(collected)}개 / 신규 {len(new_rows)}개 (기존 {len(known_ids)}개와 중복 제외)")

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
