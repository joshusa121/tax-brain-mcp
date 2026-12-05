"""2026-12-01 자동 재대조에 따른 안내 분기. 세무사 확인 전이며 계산식은 바꾸지 않는다."""

from datetime import date

SHAREHOLDER_APPLIES = date(2026, 1, 1)
CIVIL_APPLIES = date(2026, 3, 17)
RETROACTIVE_APPLIES = date(2024, 4, 25)
RECHECK_METHOD = '법제처 Open API 조문 대조(자동), 세무사 확인 전'
COMPENSATION_NOT_INCLUDED = '보상 증여 제외 규정은 반영하지 않음'


def shareholder_scope(fact):
    return ('상속인, 상속인의 배우자, 상속인의 직계비속 또는 그 직계비속의 배우자'
            if fact >= SHAREHOLDER_APPLIES else '상속인과 그 직계비속')


def substitution_reason(fact):
    if fact >= CIVIL_APPLIES:
        return '사망하거나 제1004조 결격 또는 제1004조의2 상속권 상실로 상속인이 되지 못하여'
    if fact >= RETROACTIVE_APPLIES:
        return ('사망하거나 결격이 되어(제1004조의2 상속권 상실 관련 부분은 2024-04-25 이후 '
                '상속개시분에 관한 부칙 적용·가정법원 선고 등 요건 확인 필요)')
    return '사망하거나 결격이 되어'


def reserved_share_claim(fact):
    return ('가액의 지급을 청구할 수 있고 청구한 날부터 이자가 붙는다'
            if fact >= CIVIL_APPLIES else '반환을 청구할 수 있다')


def rechecked_version(citation, fact):
    if citation == ('상속세 및 증여세법', '제3조의2', '②'):
        return '2026-01-01' if fact and fact >= SHAREHOLDER_APPLIES else '2025-10-01'
    if citation == ('민법', '제1001조', ''):
        # 소급 부분은 적용 확정이 아니라 부칙·선고 요건 확인 안내다.
        return '2026-03-17' if fact is None or fact >= RETROACTIVE_APPLIES else '2025-10-01'
    if citation == ('민법', '제1115조', '①'):
        return '2026-03-17' if fact and fact >= CIVIL_APPLIES else '2025-10-01'
    if citation == ('민법', '제1008조', ''):
        return '2026-03-17'
    return None

