"""공휴일 데이터: 법령 시행본별 규칙과 연도별 음력·선거·임시공휴일. 날짜 목록은 holidays.py가 이 데이터에서 만든다.

손으로 연도별 날짜를 적지 않는다. 법령이 바뀌면 RULE_VERSIONS에 시행본을 하나 더하고, 해마다 월력요항이 나오면
MOVABLE_DAYS에 한 해를 더한다. 출처와 확인일은 각 항목에 둔다.

법령 시행본(korean-tax law_article(as_of)·article_history 직접 조회, 2026-12-05):
- 「관공서의 공휴일에 관한 규정」 제2조(공휴일)·제3조(대체공휴일)
  · 2023-05-04 시행본: 국경일은 3·1절·광복절·개천절·한글날, 노동절 없음. 대체공휴일은 국경일·부처님오신날·어린이날·성탄절(토·일 겹침),
    설·추석(일요일 겹침), 위 공휴일끼리 평일에 겹칠 때.
  · 2026-05-01 시행본: 제2조 제6호 노동절 신설. 제3조에 노동절 포함.
  · 2026-05-11 시행본: 제2조 제2호가 「국경일에 관한 법률」의 모든 국경일(제헌절 7월 17일 포함)로 바뀜. 제3조는 그대로.
- 「공휴일에 관한 법률」 제2조: 2022-01-01(제정, 국경일 중 3·1절·광복절·개천절·한글날), 2026-05-01(노동절), 2026-05-11(모든 국경일) — 규정과 같은 내용.
  제3조는 대체공휴일을 대통령령으로 위임하며, 실제 지정 기준은 규정 제3조다.
- 세법 기한(국세기본법 제5조①, 지방세기본법 제24조①): 토·일, 「공휴일에 관한 법률」의 공휴일·대체공휴일, 근로자의 날(2025-11-11 시행본부터 「노동절 제정에 관한 법률」의 노동절).
  노동절·근로자의 날은 공휴일이 아니던 때에도 세법 기한에서는 해마다 5월 1일이 쉬는 날이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# 공휴일 종류(제2조 호별 묶음). 대체공휴일 규칙이 이 키로 쓴다.
NATIONAL = "국경일"
NEW_YEAR = "신정"
SEOL = "설날 연휴"
BUDDHA = "부처님 오신 날"
LABOR = "노동절"
CHILDREN = "어린이날"
MEMORIAL = "현충일"
CHUSEOK = "추석 연휴"
XMAS = "기독탄신일"
ELECTION = "선거일"      # 제2조 제10호의2: 임기만료 선거일(공직선거법 제34조)
TEMPORARY = "임시공휴일"  # 제2조 제11호: 국무회의 심의로 지정(규정 제4조)
SUBSTITUTE = "대체공휴일"
TAX_LABOR = "근로자의 날·노동절(세법 기한)"

# 제3조①3호의 '다른 공휴일'은 제2조 제2호~제10호(선거일·임시공휴일 제외).
OVERLAP_PEERS = frozenset({NATIONAL, NEW_YEAR, SEOL, BUDDHA, LABOR, CHILDREN, MEMORIAL, CHUSEOK, XMAS})


@dataclass(frozen=True)
class RuleVersion:
    effective: date               # 시행본 시행일(법제처 연혁)
    national_days: tuple          # (월, 일, 이름): 제2조 국경일 중 이 시행본에서 공휴일인 날
    labor_day: bool               # 노동절(5/1)이 공휴일인가
    weekend: frozenset            # 제3조①1호: 토·일과 겹치면 대체
    sunday: frozenset             # 제3조①2호: 일요일과 겹치면 대체
    overlap: frozenset            # 제3조①3호: 평일에 다른 공휴일과 겹치면 대체
    note: str


_NATIONAL_2023 = ((3, 1, "3·1절"), (8, 15, "광복절"), (10, 3, "개천절"), (10, 9, "한글날"))
_NATIONAL_ALL = ((3, 1, "3·1절"), (7, 17, "제헌절"), (8, 15, "광복절"), (10, 3, "개천절"), (10, 9, "한글날"))

RULE_VERSIONS = (
    RuleVersion(date(2023, 5, 4), _NATIONAL_2023, False,
                frozenset({NATIONAL, BUDDHA, CHILDREN, XMAS}), frozenset({SEOL, CHUSEOK}),
                frozenset({NATIONAL, SEOL, BUDDHA, CHILDREN, CHUSEOK, XMAS}),
                "제2조 제2호 국경일 중 3·1절·광복절·개천절·한글날, 제3조(2023.5.4. 개정)"),
    RuleVersion(date(2026, 5, 1), _NATIONAL_2023, True,
                frozenset({NATIONAL, BUDDHA, LABOR, CHILDREN, XMAS}), frozenset({SEOL, CHUSEOK}),
                frozenset({NATIONAL, SEOL, BUDDHA, LABOR, CHILDREN, CHUSEOK, XMAS}),
                "제2조 제6호 노동절 신설, 제3조(2026.4.30. 개정)"),
    RuleVersion(date(2026, 5, 11), _NATIONAL_ALL, True,
                frozenset({NATIONAL, BUDDHA, LABOR, CHILDREN, XMAS}), frozenset({SEOL, CHUSEOK}),
                frozenset({NATIONAL, SEOL, BUDDHA, LABOR, CHILDREN, CHUSEOK, XMAS}),
                "제2조 제2호 모든 국경일(제헌절 포함), 제3조 그대로(2026.4.30. 개정)"),
)

# 시행본별 근거 표시에 쓰는 법령 시행일 목록(법제처 연혁의 시행일). 날짜 d에 시행 중인 시행본은 d 이하의 가장 늦은 시행일이다.
VERSION_DATES: dict[tuple[str, str], tuple[date, ...]] = {
    ("관공서의 공휴일에 관한 규정", "제2조"): (date(2023, 5, 4), date(2026, 5, 1), date(2026, 5, 11)),
    ("관공서의 공휴일에 관한 규정", "제3조"): (date(2023, 5, 4), date(2026, 5, 1), date(2026, 5, 11)),
    ("공휴일에 관한 법률", "제2조"): (date(2022, 1, 1), date(2026, 5, 1), date(2026, 5, 11)),
    ("공휴일에 관한 법률", "제3조"): (date(2022, 1, 1), date(2026, 5, 1), date(2026, 5, 11)),
    ("국세기본법", "제5조"): tuple(date(int(s[:4]), int(s[4:6]), int(s[6:])) for s in (
        "20230101", "20230401", "20240101", "20240401", "20250101", "20250314", "20250615", "20250915", "20251001", "20251111",
        "20260101", "20260102", "20260602", "20260701", "20260811", "20261002")),
    ("지방세기본법", "제24조"): tuple(date(int(s[:4]), int(s[4:6]), int(s[6:])) for s in (
        "20230125", "20230314", "20230504", "20230601", "20240101", "20240701", "20250101", "20251001", "20251111", "20260205", "20261002")),
}
VERSION_CHECKED = "2026-12-05"
VERSION_METHOD = "korean-tax article_history·law_article(as_of) 원문 조회: 해당 날짜에 시행 중인 시행본; 실행 중 재확인 없음"

# 연도별 음력 명절·선거일·임시공휴일(날짜, 종류, 이름, 출처). 법령으로 계산되지 않는 날이다.
# 음력 명절: 인사혁신처 월력요항(관보 공고). 2024~2027 날짜는 2026-11-05 감수 때 표로 적었고 2026-12-05 달력으로 대조했다. 관보 호수는 확인하지 못했다.
# 임시공휴일: 국무회의 의결(규정 제4조). 지정 일자만 넣는다. 앞으로 지정될 임시공휴일은 알 수 없다.
_CALENDAR = "인사혁신처 월력요항(관보 공고, 호수 미확인)"
_ELECTION = "공직선거법 제34조①(임기만료 선거일) 계산값: 선거일 공고 날짜와 같음"
MOVABLE_DAYS: dict[int, tuple] = {
    2024: (
        (date(2024, 2, 9), SEOL, "설날 전날", _CALENDAR), (date(2024, 2, 10), SEOL, "설날", _CALENDAR), (date(2024, 2, 11), SEOL, "설날 다음 날", _CALENDAR),
        (date(2024, 4, 10), ELECTION, "제22대 국회의원선거", _ELECTION),
        (date(2024, 5, 15), BUDDHA, "부처님 오신 날", _CALENDAR),
        (date(2024, 9, 16), CHUSEOK, "추석 전날", _CALENDAR), (date(2024, 9, 17), CHUSEOK, "추석", _CALENDAR), (date(2024, 9, 18), CHUSEOK, "추석 다음 날", _CALENDAR),
        (date(2024, 10, 1), TEMPORARY, "국군의 날 임시공휴일", "국무회의 의결 임시공휴일 지정(2024), 관보 호수 미확인"),
    ),
    2025: (
        (date(2025, 1, 27), TEMPORARY, "설 연휴 임시공휴일", "국무회의 의결 2025-01-14, 뉴시스 NISX20250113_0003030503 보도, 관보 호수 미확인"),
        (date(2025, 1, 28), SEOL, "설날 전날", _CALENDAR), (date(2025, 1, 29), SEOL, "설날", _CALENDAR), (date(2025, 1, 30), SEOL, "설날 다음 날", _CALENDAR),
        (date(2025, 5, 5), BUDDHA, "부처님 오신 날", _CALENDAR),
        (date(2025, 6, 3), TEMPORARY, "제21대 대통령선거일 임시공휴일", "국무회의 의결 2025-04-08, tfmedia.co.kr/mobile/article.html?no=184713 보도, 관보 호수 미확인"),
        (date(2025, 10, 5), CHUSEOK, "추석 전날", _CALENDAR), (date(2025, 10, 6), CHUSEOK, "추석", _CALENDAR), (date(2025, 10, 7), CHUSEOK, "추석 다음 날", _CALENDAR),
    ),
    2026: (
        (date(2026, 2, 16), SEOL, "설날 전날", _CALENDAR), (date(2026, 2, 17), SEOL, "설날", _CALENDAR), (date(2026, 2, 18), SEOL, "설날 다음 날", _CALENDAR),
        (date(2026, 5, 24), BUDDHA, "부처님 오신 날", _CALENDAR),
        (date(2026, 6, 3), ELECTION, "제9회 전국동시지방선거", _ELECTION),
        (date(2026, 9, 24), CHUSEOK, "추석 전날", _CALENDAR), (date(2026, 9, 25), CHUSEOK, "추석", _CALENDAR), (date(2026, 9, 26), CHUSEOK, "추석 다음 날", _CALENDAR),
    ),
    2027: (
        (date(2027, 2, 6), SEOL, "설날 전날", _CALENDAR), (date(2027, 2, 7), SEOL, "설날", _CALENDAR), (date(2027, 2, 8), SEOL, "설날 다음 날", _CALENDAR),
        (date(2027, 5, 13), BUDDHA, "부처님 오신 날", _CALENDAR),
        (date(2027, 9, 14), CHUSEOK, "추석 전날", _CALENDAR), (date(2027, 9, 15), CHUSEOK, "추석", _CALENDAR), (date(2027, 9, 16), CHUSEOK, "추석 다음 날", _CALENDAR),
    ),
}
TABLE_YEARS = tuple(sorted(MOVABLE_DAYS))
