"""검색 카테고리 -> 상품명 키워드. products에 카테고리 컬럼이 없어서 상품명으로 거른다.

키는 ui/presets/presets.js의 검색 예시 id와 같아야 함(UI select가 그 목록으로 만들어짐).
analysis/pipeline.py의 CATEGORY_KEYWORDS(실험용, 스탠드 통합)를 장/단스탠드로 나눈 버전.
장/단 구분 키워드가 없는 스탠드 상품(약 15%)은 카테고리 검색에서 빠지고 전체 검색에서만 나온다.
"""

CATEGORY_KEYWORDS = {
    "floor-stand": ["장스탠드", "장 스탠드", "플로어", "롱스탠드"],
    "table-stand": ["단스탠드", "단 스탠드", "탁상", "책상", "미니스탠드", "테이블스탠드", "테이블 스탠드", "테이블 램프", "테이블램프"],
    "pendant": ["펜던트", "식탁등"],
    "wall": ["벽등", "벽부등", "벽조명", "직부등"],
    "ceiling": ["천장등", "방등"],
    "mood": ["무드등", "수유등", "취침등"],
}


def name_patterns(category: str | None) -> list[str] | None:
    """SQL `name like any($n)`용 패턴. 카테고리 없으면 None(필터 안 함)."""
    if not category:
        return None
    return [f"%{kw}%" for kw in CATEGORY_KEYWORDS[category]]
