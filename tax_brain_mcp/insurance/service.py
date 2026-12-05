"""원본 결과 재계산·보정 없이 입력 범위와 근거 봉투만 담당한다."""
from fractions import Fraction

from ..inheritance.input_validation import validate
from ..vendor.openhago_withholding import insurance as engine
from .evidence import envelop
from .rules import CARE_UNKNOWN, EMPLOYMENT_UNKNOWN, ENGINE, preparation, rules
from .schema import EstimateInput, INSURANCES, RulesInput


def exact(value):
    if isinstance(value, Fraction):
        return {'분자': value.numerator, '분모': value.denominator}
    if isinstance(value, dict):
        return {k: exact(v) for k, v in value.items()}
    return value


def rules_result(insurance):
    p = validate(RulesInput, insurance, prefix=('insurance',))
    supported = p.보험월.startswith('2026-') and p.근로자유형 == '일반근로자'
    unknown = []
    if not supported:
        unknown.append('2026 일반근로자 정상 월 이외 계산 미지원; 가입자격을 추정하지 않음')
    info = rules(p.보험월) if p.보험월.startswith('2026-') else preparation() if p.보험월.startswith('2027-') else {}
    selected = {k: v for k, v in info.items() if k in p.선택보험}
    if '고용보험' in selected:
        unknown.append(EMPLOYMENT_UNKNOWN)
    if p.보험월 >= '2026-11' and p.보험월.startswith('2026-') and '장기요양' in selected:
        unknown.append(CARE_UNKNOWN)
    return envelop({'보험월': p.보험월, '근로자유형': p.근로자유형, '계산지원': supported,
                    '적용여부': '입력 자격·부과·정상 월 확인 시 가능' if supported else '범위 밖',
                    '구분': '2027 준비 상태(계산 없음)' if p.보험월.startswith('2027-') else '규칙 안내',
                    '보험별': selected, '입력스키마': EstimateInput.model_json_schema(), '계산엔진': ENGINE}, p.보험월, unknown)


def estimate_result(insurance):
    p = validate(EstimateInput, insurance, prefix=('insurance',))
    unknown = []
    exceptions = list(p.예외)
    if p.지급일 and p.지급일.strftime('%Y-%m') != p.보험월:
        exceptions.append('지급월과 보험월 불일치')
    if not p.보험월.startswith('2026-') or p.근로자유형 != '일반근로자' or exceptions:
        result = {'보험월': p.보험월, '계산지원': False, '오류': '2026년 일반근로자 정상 월 범위 밖: 계산하지 않음',
                  '예외': exceptions, '계산엔진': ENGINE}
        if p.보험월.startswith('2027-'):
            result['준비상태'] = preparation()
        return envelop(result, p.보험월, ['범위 밖 입력의 보험료·합계·실수령액 미산출'])
    detail = {}
    raw = {}
    rule = rules(p.보험월)
    for name in INSURANCES:
        status = getattr(p.가입부과, name)
        item = {'가입부과': status, '참고액': None, '상태': '미확인', '규칙': rule[name]}
        if status in ('비가입', '부과제외'):
            item.update(참고액=0, 상태=status, 사유=f'사용자가 확인한 {status}; 자격 자동 판정 아님')
        elif name == '산재보험':
            item.update(참고액=0, 상태='참고액', 사유='일반 근로자의 산재보험료는 사업주 부담; 자격 추정 아님')
            if status == '미확인':
                unknown.append('산재보험: 가입부과 미확인(일반 근로자 부담 0원 원칙만 표시)')
        elif status == '미확인':
            unknown.append(f'{name}: 가입·부과 여부 미확인; 0원으로 추정하지 않음')
        else:
            missing = []
            if name == '국민연금':
                missing = [k for k in ('연금기준소득월액', '연금적용월') if getattr(p, k) is None]
                if not missing:
                    raw[name] = engine.pension(p.연금기준소득월액, p.보험월)
            elif name == '건강보험':
                missing = [k for k in ('건강보수월액', '건강적용월') if getattr(p, k) is None]
                if not missing:
                    raw[name] = engine.health(p.건강보수월액)
            elif name == '장기요양':
                if '건강보험' not in raw:
                    missing = ['같은 계산의 건강보험 근로자 참고액']
                else:
                    raw[name] = engine.care(raw['건강보험']['after'], p.보험월)
            elif name == '고용보험':
                missing = ['고용지급보수'] if p.고용지급보수 is None else []
                if not missing:
                    raw[name] = engine.employment(p.고용지급보수)
            if missing:
                unknown.append(f'{name}: {", ".join(missing)} 미확인; 계산하지 않음')
            else:
                item.update(참고액=raw[name]['after'], 상태='참고액', 단계별값=exact(raw[name]),
                            한도절사사유=rule[name]['절사'])
        # These uncertainties are not cleared by a notice, zero amount or enrollment input.
        if name == '고용보험':
            unknown.append(EMPLOYMENT_UNKNOWN)
            item['단수확인상태'] = '미확인'
        if name == '장기요양' and p.보험월 >= '2026-11':
            unknown.append(CARE_UNKNOWN)
            item['공식계산기차이'] = CARE_UNKNOWN
        if name in p.고지액:
            item['고지액'] = p.고지액[name]
            item['고지액설명'] = '사용자 제공 근로자분; 계산 기준액·단계·미확인을 대체하지 않음'
            item['고지액차이'] = p.고지액[name] - item['참고액'] if item['참고액'] is not None else None
        detail[name] = item
    return envelop({'보험월': p.보험월, '입력': p.model_dump(mode='json'), '계산지원': True,
                    '보험별': detail, '계산엔진': ENGINE,
                    '합계안내': '확정 공제합계·실수령액을 제공하지 않음'}, p.보험월, unknown)
