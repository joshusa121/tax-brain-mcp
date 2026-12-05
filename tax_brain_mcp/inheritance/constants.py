"""원본 report.py의 법령 메타데이터. 실제 원문은 보관하지 않는다."""

import re
from datetime import date

LAW_AS_OF = "20251001"
LAW_CHECKED = "상속세 및 증여세법 2025-10-01 시행본. 법제처 원문 수동 대조 2026-11-05, 조문 존재 확인은 같은 시행본 기준일로 호출"
LAW_VERSION = date.fromisoformat(LAW_AS_OF).isoformat()
LAW_CHECKED_DATE = re.search(r"수동 대조 (\d{4}-\d{2}-\d{2})", LAW_CHECKED).group(1)

# 사용자가 제공한 법제처 원문 확인 기록. 조문 본문은 저장하지 않는다.
CITATION_VERSIONS = {("민법", "제1078조", ""): ("2026-03-17", "2026-12-01"),
                     # v0.3.1: korean-tax law_article(as_of=20261205) 직접 조회. 상속포기 기한 휴일 이월(D1)
                     ("민법", "제161조", ""): ("2026-03-17", "2026-12-05")}

# v0.2.1: 2026-12-03 korean-tax law_article(as_of=20251001) 직접 조회.
PATCH_RECHECKED = {
    ('상속세 및 증여세법', article, paragraph)
    for article, paragraphs in {
        '제66조': [''], '제23조의2': ['①', '②'], '제67조': ['①', '④'],
        '제2조': ['8호'], '제71조': ['①', '②1호나목'], '제69조': ['①'],
        '제27조': [''], '제18조': [''], '제26조': [''], '제28조': ['①', '②'], '제19조': ['①', '②'],
    }.items() for paragraph in paragraphs
} | {('상속세 및 증여세법 시행령', '제63조', p) for p in ['①', '②']} | {
    ('상속세 및 증여세법 시행령', '제50조', '⑦'), ('지방세법', '제20조', '①'), ('민법', '제921조', '')}
