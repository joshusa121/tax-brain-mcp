"""기한의 특례용 공휴일 달력. 날짜 목록은 손으로 적지 않고 holiday_data의 법령 시행본 규칙에서 만든다.

두 달력이 있다.
- 세법 기한(`is_holiday`·`next_business_day`): 국세기본법 제5조①·지방세기본법 제24조① — 토·일, 「공휴일에 관한 법률」의 공휴일·대체공휴일,
  근로자의 날·노동절(5월 1일은 공휴일이 아니던 때에도 해마다 쉬는 날).
- 민법 기간(`is_civil_holiday`·`next_civil_business_day`): 민법 제161조 — 토요일과 「관공서의 공휴일에 관한 규정」의 공휴일(일요일 포함).
  노동절·제헌절은 그 날짜에 시행 중인 시행본이 공휴일로 정한 때부터만 쉬는 날이다.

각 날짜는 그 날짜에 시행 중인 시행본(RULE_VERSIONS)의 규칙으로 판단한다. 연도별 음력 명절·선거일·임시공휴일은 MOVABLE_DAYS에서 온다.
그 표가 없는 해는 토·일·고정 공휴일·계산 가능한 대체공휴일만 반영한 날짜를 돌려주고 `confirmed=False`로 표시한다. 모르는 공휴일은 기한을 늦출 뿐이므로
현행 시행본 규칙 안에서는 이 날짜가 가장 이른 가능 날짜다.
보유한 첫 시행본(2023-05-04) 이전 날짜에는 시행본을 소급하지 않는다. 그 기간은 `Roll.date=None`(`unavailable=True`)으로 돌려주고 가장 이른 날짜도 주장하지 않는다.
임시공휴일은 지정될 때까지 알 수 없으므로 표가 있는 해도 지정되지 않은 날을 보장하지 않는다(규정 제4조).
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import NamedTuple

from .holiday_data import (
    CHILDREN, LABOR, MEMORIAL, MOVABLE_DAYS, NEW_YEAR, OVERLAP_PEERS, RULE_VERSIONS, SUBSTITUTE, TABLE_YEARS, TAX_LABOR, XMAS,
    VERSION_DATES, NATIONAL, RuleVersion,
)

__all__ = ["TABLE_YEARS", "has_table", "is_holiday", "is_civil_holiday", "next_business_day", "next_civil_business_day",
           "roll_tax", "roll_civil", "Roll", "dated", "rule_version_on", "version_on", "holiday_name"]

LABOR_DAY_PUBLIC_HOLIDAY_FROM = RULE_VERSIONS[1].effective


class Roll(NamedTuple):
    date: date | None          # 첫 시행본 이전이면 None(공휴일을 판단할 근거 없음)
    confirmed: bool            # 확인한 모든 날의 해가 MOVABLE_DAYS에 있으면 True
    substitute_used: bool      # 밀리는 동안 대체공휴일을 밟았는가
    skipped: tuple             # 밀린 날들(date)
    unconfirmed_years: tuple   # 표가 없는 해
    unavailable: bool = False  # 보유한 첫 시행본 이전 날짜: 공휴일 판단 불가


def has_table(year: int) -> bool:
    return year in MOVABLE_DAYS


FIRST_EFFECTIVE = RULE_VERSIONS[0].effective


def rule_version_on(d: date) -> RuleVersion | None:
    """날짜 d에 시행 중인 공휴일 규정 시행본. 보유한 첫 시행본보다 앞선 날짜는 None(소급 적용하지 않는다)."""
    current = None
    for v in RULE_VERSIONS:
        if v.effective <= d:
            current = v
    return current


def version_on(law: str, article: str, d: date) -> date | None:
    """근거 표시용: 날짜 d에 시행 중인 시행본의 시행일. 목록 첫 시행일보다 앞서면 None(미확인)."""
    cur = None
    for e in VERSION_DATES[(law, article)]:
        if e <= d:
            cur = e
    return cur


def _fixed(year: int, tax: bool):
    """해마다 같은 날짜의 공휴일: (날짜, 종류, 이름). 날짜별 시행본 규칙을 적용한다."""
    out = []
    for m, dd, cat, name in ((1, 1, NEW_YEAR, "1월 1일"), (5, 5, CHILDREN, "어린이날"), (6, 6, MEMORIAL, "현충일"), (12, 25, XMAS, "기독탄신일")):
        out.append((date(year, m, dd), cat, name))
    d = date(year, 5, 1)
    v1 = rule_version_on(d)
    if v1 is None:
        pass
    elif v1.labor_day:
        out.append((d, LABOR, "노동절"))
    elif tax:
        out.append((d, TAX_LABOR, "근로자의 날"))
    for m, dd, name in {x for v in RULE_VERSIONS for x in v.national_days}:
        d = date(year, m, dd)
        v = rule_version_on(d)
        if v is not None and any(x[:2] == (m, dd) for x in v.national_days):
            out.append((d, NATIONAL, name))
    return out


@lru_cache(maxsize=None)
def _year(year: int, tax: bool) -> dict:
    """연도의 공휴일: {날짜: (종류, 이름)}. 대체공휴일은 제3조 규칙으로 계산한다(① 겹침 → 다음 첫 비공휴일, ② 같은 날이면 그 다음, ③ 토요일이면 그 다음)."""
    items: dict[date, list] = {}
    for d, cat, name in _fixed(year, tax):
        items.setdefault(d, []).append((cat, name))
    for d, cat, name, _src in MOVABLE_DAYS.get(year, ()):
        items.setdefault(d, []).append((cat, name))
    triggers = []
    for d in sorted(items):
        v = rule_version_on(d)
        if v is None:
            continue
        cats = {c for c, _ in items[d]}
        peers = [c for c in cats if c in OVERLAP_PEERS]
        wd = d.weekday()
        if (wd >= 5 and cats & v.weekend) or (wd == 6 and cats & v.sunday) or (wd < 5 and len(peers) >= 2 and cats & v.overlap):
            triggers.append(d)
    subs: dict[date, tuple] = {}
    for t in triggers:
        c = t + timedelta(days=1)
        while c.weekday() >= 5 or c in items or c in subs:   # 일요일·기존 공휴일·앞선 대체공휴일 건너뜀, 토요일이면 다음(제3조②③)
            c += timedelta(days=1)
        subs[c] = (SUBSTITUTE, f"{t.month}월 {t.day}일 대체공휴일")
    out = {d: v[0] for d, v in items.items()}
    out.update(subs)
    return out


def holiday_name(d: date, tax: bool = False) -> str | None:
    if d.weekday() == 6:
        return "일요일"
    hit = _year(d.year, tax).get(d)
    return hit[1] if hit else None


def is_civil_holiday(d: date) -> bool:
    """민법 제161조의 기간 말일 판단: 토요일 또는 공휴일(일요일 포함)."""
    return d.weekday() >= 5 or d in _year(d.year, False)


def is_holiday(d: date) -> bool:
    """세법 기한 특례(국세기본법 제5조①): 토·일·공휴일·대체공휴일·근로자의 날(노동절)."""
    return d.weekday() >= 5 or d in _year(d.year, True)


def _roll(d: date, holiday, tax: bool) -> Roll:
    if d < FIRST_EFFECTIVE:
        # 보유한 시행본 이전: 공휴일 규정을 소급하지 않는다. 날짜도, '가장 이른 가능 날짜'도 내지 않는다.
        return Roll(None, False, False, (), (d.year,), True)
    skipped = []
    years = {d.year}
    sub = False
    cur = d
    while holiday(cur):
        skipped.append(cur)
        if (cur.weekday() < 5 and _year(cur.year, False).get(cur, ("",))[0] == SUBSTITUTE) or \
           (cur.weekday() < 5 and _year(cur.year, True).get(cur, ("",))[0] == SUBSTITUTE):
            sub = True
        cur += timedelta(days=1)
        years.add(cur.year)
    return Roll(cur, all(has_table(y) for y in years), sub, tuple(skipped), tuple(sorted(y for y in years if not has_table(y))))


def roll_tax(d: date) -> Roll:
    """세법 기한: d가 휴일이면 다음 평일. 표 없는 해를 지나면 confirmed=False(가장 이른 가능 날짜)."""
    return _roll(d, is_holiday, True)


def roll_civil(d: date) -> Roll:
    """민법 기간: d가 토요일·공휴일이면 익일(연속되면 첫 평일)."""
    return _roll(d, is_civil_holiday, False)


def next_business_day(d: date) -> date:
    """세법 기한을 옮긴 날짜. 공휴일을 판단할 수 없는 구간(첫 시행본 이전)은 d를 그대로 돌려준다 — 확정값으로 쓰지 말고 roll_tax를 쓴다."""
    return roll_tax(d).date or d


def next_civil_business_day(d: date) -> date:
    return roll_civil(d).date or d


def dated(citation: tuple, d: date) -> tuple:
    """근거에 '이 기한의 법정 말일'을 붙인다. 근거 표시는 그 날짜에 시행 중인 시행본을 가리킨다."""
    return (*citation[:3], d.isoformat())
