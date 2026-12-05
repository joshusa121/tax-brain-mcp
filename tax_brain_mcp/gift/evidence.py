"""v0.1~v0.3과 같은 봉투. 근거는 저장소의 gift/sources.json에서만 읽고 실행 중 네트워크를 쓰지 않는다."""
from datetime import date
from functools import lru_cache
import json
from pathlib import Path

from pydantic import model_validator

from ..envelope import Basis, EvidenceEnvelope, ReferenceDates, collect_citations, make_basis, split_dated

HERE = Path(__file__).parent
CHECKED = date(2026, 12, 5)
LAW_VERSION = date(2026, 1, 2)
FIRST_UNSUPPORTED = date(2027, 1, 1)
FIRST_SUPPORTED = date(2016, 1, 1)
UPSTAGE_VERSION = '0.77.0'
CALENDAR_LAWS = ('공휴일에 관한 법률', '관공서의 공휴일에 관한 규정')  # 기한 달력의 근거(inheritance.holiday_data): 근거 표시는 envelope.make_basis

CALC_UNSUPPORTED_2027 = '계산 미지원(Upstage가 2026-12-31까지만 받음)'
LOW_PRICE_SCOPE = '분기·증빙 목록만, 계산 안 함'
SCOPE = ('거주자 수증자, 증여일 2016-01-01~2026-12-31(단 시행본을 확인한 2016-09-01 이후 증여만 규칙을 판정하고 그 이전은 미확인)의 현금·예금·상장주식·일반 부동산·채무 낀 부동산 증여 8개 쟁점의 '
         '분기·증빙·질문·기한·Upstage 입력 매핑. 2027-01-01 이후 증여는 분기·일정만 제공하며 ' + CALC_UNSUPPORTED_2027
         + '. 저가양수·고가양도(상증법 제35조)는 ' + LOW_PRICE_SCOPE + '.')
NOTICE = ('이 응답은 입력만으로 분기·증빙을 점검한 추정이며 세무 자문이 아님(추정이며 세무 자문이 아님). '
          '세액 미계산: 세액·과세표준·평가액·실제 공제 적용 결과는 계산하지 않으며 Upstage korean-tax-calc 도구 입력 초안만 낸다. '
          '"해당가능"·"판단필요"는 확정이 아니다. 답에 판단을 쓸 때 근거의 인용문을 그대로 붙인다.')
RETURN_EXTENSION_NOTICE = ('반환 기한(법4④ 후단, 법53조의2⑤)의 국세기본법 제5조 휴일 연장 적용은 미확인: 법정 말일과 연장 시 날짜를 함께 표시했으며 어느 쪽도 확정하지 않는다.')
EXCLUDED = [
    '증여세액·과세표준·평가액과 실제 공제 적용 결과 계산(Upstage korean-tax-calc 도구로 계산; 이 도구는 법정 한도에서 입력한 기사용액을 단순 차감한 잔여 한도만 표시)',
    '부담부증여의 양도소득세·취득세 계산과 절세 최적안',
    '사실인정의 확정(조세회피목적, 정당한 사유, 자력 취득 여부): 도구는 판단필요로만 표시',
    '가산세 계산, 연부연납·물납',
    '비거주자 수증, 법인 관련 의제(법45조의3·4·5), 자본거래(법38~41의5), 신탁이익(법33), 보험금(법34)',
]


class GiftEnvelope(EvidenceEnvelope):
    @model_validator(mode='after')
    def flag_dates(self):
        return self


@lru_cache(maxsize=1)
def sources():
    return json.loads((HERE / 'sources.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def rules():
    return json.loads((HERE / 'rules.json').read_text(encoding='utf-8'))


def rule_start(rule_id):
    return date.fromisoformat(next(r['검증시작일'] for r in rules() if r['규칙'] == rule_id))


def rule_citations():
    return [tuple(c) for rule in rules() for c in rule['근거']]


@lru_cache(maxsize=1)
def _index():
    table = sources()['근거']
    out = {}
    for key, entry in table.items():
        law, article, as_of = key.split('|')
        out.setdefault((law, article), []).append((as_of, entry))
    return out


def basis_for(citation, fact):
    """(Basis, 미확인 문구 또는 None). 증여일 시점 시행본을 고른다: 증여일 이전에 시행된 조회본 중 가장 늦은 것.
    그런 조회본이 없으면 가장 이른 조회본을 쓰되 시점 불일치를 미확인으로 돌려준다."""
    law, article, paragraph = citation
    table = sources()['근거']
    if article.startswith('통칙 '):
        return _basis(table[f'{law}|{article}|2024'], article), None
    if article.startswith('집행기준'):
        return _basis(table[f'{law}|{article}|2026'], article), None
    paragraph, _, tag = paragraph.partition('@')
    shown = f'{article} {paragraph}'.strip()
    if tag:
        return _basis(table[f'{law}|{article}|{tag}'], shown), None
    candidates = [(a, e) for a, e in _index()[(law, article)] if a not in ('20250313', '20250314', '20231231', '20200608')]
    if fact and fact >= FIRST_UNSUPPORTED:
        for a, e in candidates:
            if a == '20270101':
                return _basis(e, shown), None
    usable = [(a, e) for a, e in candidates if a != '20270101']
    note = None
    if fact:
        in_force = [(e['시행본'], a, e) for a, e in usable if e['시행본'] and date.fromisoformat(e['시행본']) <= fact]
        if in_force:
            _, _, entry = max(in_force, key=lambda x: (x[0], x[1]))
        else:
            _, _, entry = min((e['시행본'], a, e) for a, e in usable)
            note = f'{law} {article}: 증여일({fact.isoformat()}) 시점 시행본 문구 미확인(보유 최초 조회본 {entry["시행본"]})'
        if fact >= FIRST_UNSUPPORTED:
            note = f'{law} {article}: 2027-01-01 기준 재조회 안 함(2026-12-05 조회본 사용); 2027 시행본 미확인'
    else:
        entry = max((e['시행본'], e) for a, e in usable)[1]
    return _basis(entry, shown), note


def _basis(entry, shown):
    return Basis(**{**entry, '조항': shown if entry['종류'] == '조문' else entry['조항']})


def unverified(bases_keys, fact):
    """인용한 근거에 해당하는 보유 규칙의 미확인만 골라 붙인다."""
    notes = []
    flat = ' '.join(bases_keys)
    if '집행기준' in flat or '통칙 47-36' in flat:
        notes.append('기본통칙 47-0…2·47-36…6 이번 재조회에 포함되지 않음; 집행기준 47-0-1·2, 47-36-1~6은 항목명·쪽만 확인, PDF 본문 미확인')
    if '제53조 제4호@' in flat or '제53조 제4호(' in flat:
        notes.append('법률 제20777호 부칙 제4조 원문 미확인: 기타친족 경계일은 법53 4호 시행본 2025-03-14 연혁으로만 확인')
    if '시행령 제34조' in flat:
        notes.append('영34② 국세청장 별도 기준 미확인')
    if '제45조의2' in flat:
        notes.append('부동산 실권리자명의 등기에 관한 법률 원문 미조회')
    return notes


def law_version(versions, fact):
    """증여일 시점 상증법 시행본: 인용한 조회본 중 증여일 이전에 시행된 가장 늦은 것. 없으면 가장 이른 조회본."""
    if not versions:
        return LAW_VERSION
    eligible = [v for v in versions if fact is None or v <= fact]
    return max(eligible) if eligible else min(versions)


def envelop(result, *, fact, today, unknown=(), extra_citations=(), note_2027=False, notice_extra=''):
    # 기한별 근거는 상속 기한과 같은 방식: 근거 배열은 3값 그대로, 법정 말일별 시행본은 결과 안 `기한별_근거`(최상위 키는 7개 유지).
    dated_found: list = []
    result = split_dated(result, dated_found)
    dated_bases = [make_basis(c, fact) for c in dict.fromkeys(dated_found)]
    if dated_bases:
        result = {**result, '기한별_근거': [b.model_dump(mode='json') for b in dated_bases]}
    dated_laws = {(b.법령, b.조항.split()[0]) for b in dated_bases if b.원문확인일 is not None}
    citations = list(dict.fromkeys([*collect_citations(result), *extra_citations]))
    bases, notes, versions = [], [], []
    for citation in citations:
        if citation[0] in CALENDAR_LAWS:
            basis, note = make_basis(citation, fact), None
        else:
            basis, note = basis_for(citation, fact)
            if (citation[0], citation[1]) in dated_laws:
                note = None  # 기한을 옮긴 날의 시행본은 기한별_근거로 따로 낸다
        bases.append(basis)
        if note:
            notes.append(note)
        if basis.법령 == '상속세 및 증여세법' and basis.종류 == '조문' and basis.시행본 and '@' not in citation[2]:
            versions.append(basis.시행본)
    keys = [f'{c[0]} {c[1]} {c[2]}' for c in citations]
    missing = [*unknown, *notes, *unverified(keys, fact)]
    for basis in bases:
        if basis.원문확인일 is None and (basis.법령, basis.조항.split()[0]) not in dated_laws:
            missing.append(f'{basis.법령} {basis.조항}: 개별 시행본·원문 확인 미확인')
    if fact is None:
        missing.append('증여일 미입력')
    elif fact < LAW_VERSION:
        missing.append(f'증여일이 보유 시행본({LAW_VERSION.isoformat()})보다 앞섬: 당시 시행 조문과의 차이 미확인(법53 4호 2025-03-14 경계만 확인)')
    elif fact >= FIRST_UNSUPPORTED:
        missing.append('증여일이 2027 이후: 2027 세법개정 공포분의 조회원 반영 여부와 개별 조문의 2027 시행본 미확인')
    excluded = list(EXCLUDED)
    note_2027 = note_2027 or bool(fact and fact >= FIRST_UNSUPPORTED)  # 2027 이후 증여는 오류 응답에도 계산 미지원을 표시
    if fact and fact >= FIRST_UNSUPPORTED and CALC_UNSUPPORTED_2027 not in ' '.join(missing):
        missing.append(CALC_UNSUPPORTED_2027)
    if note_2027:
        excluded.insert(0, CALC_UNSUPPORTED_2027 + ': 2027 증여는 분기·일정만 제공')
    return GiftEnvelope(
        결과=result, 근거=bases,
        기준일=ReferenceDates(사실기준일=fact, 법령시행본=law_version(versions, fact), 원문확인일=CHECKED, 응답일=today),
        미확인=list(dict.fromkeys(missing)), 미반영=excluded, 적용범위=SCOPE, 안내=NOTICE + (' ' + notice_extra if notice_extra else ''),
    ).model_dump(mode='json')
