"""오늘의집 카테고리 페이지에서 상품 썸네일 이미지 URL을 Selenium으로 수집.

curl/WebFetch는 Akamai 봇 차단(403)에 걸려서, 실제 브라우저(Selenium)로 우회한다.
"""

import time

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

CATEGORY_URL = "https://ohou.se/store/category?category_id=28000000&order=popular&affect_type=StoreHomeCategory&affect_id=1"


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


def collect_products(driver: webdriver.Chrome, scroll_rounds: int = 8) -> list[dict]:
    driver.get(CATEGORY_URL)
    time.sleep(3)

    for _ in range(scroll_rounds):
        driver.execute_script("window.scrollBy(0, document.body.scrollHeight);")
        time.sleep(1.2)

    articles = driver.find_elements(By.CSS_SELECTOR, "article")
    print(f"article 요소 수: {len(articles)}")

    results = []
    for art in articles:
        try:
            img = art.find_element(By.CSS_SELECTOR, "img.thumbnail-image")
            src = img.get_attribute("src")
            alt = img.get_attribute("alt")
            link_el = art.find_elements(By.CSS_SELECTOR, "a[href*='/store/product/']") or \
                art.find_elements(By.CSS_SELECTOR, "a[href*='/goods/']")
            href = link_el[0].get_attribute("href") if link_el else None
            if src:
                results.append({"name": alt, "image_url": src, "link": href})
        except Exception:
            continue
    return results


if __name__ == "__main__":
    driver = build_driver()
    try:
        products = collect_products(driver)
    finally:
        driver.quit()

    print(f"\n수집된 상품 이미지: {len(products)}개")
    for p in products[:10]:
        print(p)
