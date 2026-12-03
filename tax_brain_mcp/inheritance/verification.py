"""확인 범위와 문구. 미확정 법률 쟁점은 계산식을 바꾸지 않고 표시한다."""

SPOUSE_DEADLINE_UNVERIFIED = '미확인: 배우자 분할기한은 기존 법정 말일을 기산점으로 유지했다. 휴일 연장된 실제 신고기한을 기산점으로 삼는지 특정 해석례 확인이 필요하다.'
PRESUMED_CAP_UNVERIFIED = '미확인: 추정상속재산의 배우자공제 한도 포함 여부는 독립 확인되지 않았다. 기존 계산을 유지했으며 연결 계산기와 한도 정의가 다를 수 있다.'
FILING_CREDIT_GUIDANCE = '기한 내 신고하면 세대생략 가산액을 포함한 산출세액에서 징수유예액과 법정 공제·감면액을 뺀 금액의 3%를 공제한다.'

RULINGS = {
    ('기획재정부', '재산세제과-1554', '2022-12-21'): ('010000000000555101', '실재·요지 확인; 본문 전문 미확인'),
    ('국세청', '서면-2021-법규재산-5066', '2022-12-22'): ('010000000000564853', '실재·요지·사실관계 확인; 회신 전문 완전성 미확인'),
    ('국세청', '서면인터넷방문상담4팀-1447', '2008-06-17'): ('010000000000048696', '실재·분모 요지 확인; 분자 결론 및 직접 회신 전문 미확인'),
}
PRESUMED_RULINGS = list(RULINGS)[:2]
SKIP_RULING = list(RULINGS)[2]
ADDRESS_RULING = ('국세청', '서면-2025-법규재산-0574', '2025-12-02')
RULINGS[ADDRESS_RULING] = ('200000000000018607', '요지 및 본문에 수록된 기본통칙 67-0…1의 2024-03-15 개정·적용례 확인')


def address_caveats(intake):
    notes = []
    if intake.주소_미확인:
        notes.append('주소 미확인: ' + ', '.join(intake.주소_미확인) + '. 거주자 여부로 외국 주소를 추정하지 않았다. 외국 주소가 확인되지 않은 기한은 6개월 잠정값이며 9개월 적용 여부를 확인해야 한다.')
    if intake.상속개시일 and intake.상속개시일.isoformat() < '2024-03-15':
        notes.append('미확인: 2024-03-15 전 상속개시분의 외국 주소 요건과 기본통칙 적용시기를 별도 확인해야 한다.')
    return notes


def review_caveats(intake):
    notes = address_caveats(intake)
    if intake.상속인.배우자:
        notes.append(SPOUSE_DEADLINE_UNVERIFIED)
        if intake.추정상속:
            notes.append(PRESUMED_CAP_UNVERIFIED)
    for i, r in enumerate(intake.부동산):
        if r.담보_미확인:
            notes.append(f'부동산 {i + 1} 담보 평가 확정 보류: ' + ', '.join(r.담보_미확인) + '. 일반 평가액만 잠정 사용했으므로 세액·분할안도 미확정이다.')
    for i, minor in enumerate(intake.상속인.세대생략_미성년):
        if minor.상속유증액 > 0 and minor.사전증여_재산가액 is None:
            notes.append(f'미성년 손자녀 {i + 1} 본인 사전증여 미확인: 현재 할증은 사전증여를 더하지 않은 잠정값이다. 0원으로 확인된 것이 아니며 합산액이 20억원을 초과하면 40%가 되어 납부할세액이 늘 수 있다.')
    if intake.추정상속:
        notes.extend(f'{key[1]}({key[2]}): {RULINGS[key][1]}' for key in PRESUMED_RULINGS)
    if intake.상속인.세대생략_상속액:
        notes.append(f'{SKIP_RULING[1]}({SKIP_RULING[2]}): {RULINGS[SKIP_RULING][1]}')
    return notes
