"""원본 report.py의 법령 메타데이터. 실제 원문은 보관하지 않는다."""

import re
from datetime import date

LAW_AS_OF = "20251001"
LAW_CHECKED = "상속세 및 증여세법 2025-10-01 시행본. 법제처 원문 수동 대조 2026-11-05, 조문 존재 확인은 같은 시행본 기준일로 호출"
LAW_VERSION = date.fromisoformat(LAW_AS_OF).isoformat()
LAW_CHECKED_DATE = re.search(r"수동 대조 (\d{4}-\d{2}-\d{2})", LAW_CHECKED).group(1)

# 사용자가 제공한 법제처 원문 확인 기록. 조문 본문은 저장하지 않는다.
CITATION_VERSIONS = {("민법", "제1078조", ""): ("2026-03-17", "2026-12-01")}
