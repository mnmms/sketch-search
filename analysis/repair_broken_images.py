"""CSV에 placeholder(data:image/...) image_url로 남은 행을 상품 상세페이지 og:image로 복구.

카테고리 목록 페이지는 재방문할 때마다 노출 상품이 섞여서(추천/광고 순서 변동)
같은 product_id가 다시 나온다는 보장이 없어 재스크래핑으로 복구가 안 됨.
상세페이지(`store.ohou.se/goods/<id>`)의 og:image는 lazy-load 없이 고정으로
박혀있어서 훨씬 안정적.
"""
from pathlib import Path

import pandas as pd
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
CSV_PATH = DATA_ROOT / "ohou_lighting_products_final.csv"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def build_driver() -> webdriver.Chrome:
    """scrape_ohou_multi.py와 동일한 봇 차단(Akamai) 우회 설정.

    이게 빠지면 같은 세션에서 두 번째 상세페이지 요청부터 바로 차단당해서
    og:image를 못 읽는다(실측: 첫 요청만 성공, 이후 전부 실패).
    """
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


def fetch_og_image(driver, product_id: int) -> str | None:
    driver.get(f"https://store.ohou.se/goods/{product_id}")
    try:
        WebDriverWait(driver, 8).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'meta[property="og:image"]'))
        )
    except Exception:
        return None
    el = driver.find_elements(By.CSS_SELECTOR, 'meta[property="og:image"]')
    return el[0].get_attribute("content") if el else None


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    broken = df[df["image_url"].str.startswith("data:")]
    print(f"복구 대상: {len(broken)}개")

    driver = build_driver()
    fixed, failed = 0, []
    try:
        for _, row in broken.iterrows():
            pid = int(row["product_id"])
            og_image = fetch_og_image(driver, pid)
            if not og_image:
                failed.append(pid)
                continue

            df.loc[df["product_id"] == pid, "image_url"] = og_image
            dest = DATA_ROOT.parent / row["image_path"]
            try:
                resp = requests.get(og_image, headers=HEADERS, timeout=10)
                resp.raise_for_status()
                dest.write_bytes(resp.content)
                fixed += 1
            except Exception as e:
                print(f"  #{pid} 다운로드 실패: {e}")
                failed.append(pid)
    finally:
        driver.quit()

    df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    print(f"\n완료: {fixed}/{len(broken)} 복구, 실패 {len(failed)}: {failed}")


if __name__ == "__main__":
    main()
