import json
from pathlib import Path

import pytest

from tax_brain_mcp.inheritance.plans import SPECIFIC_LEGACY_ASSUMPTION
from tax_brain_mcp.inheritance.legal_wording import COMPENSATION_NOT_INCLUDED, RECHECK_METHOD
from tax_brain_mcp.inheritance.schema import Intake
from tax_brain_mcp.server import inheritance_review, inheritance_split_plans
from tests.test_envelope import EXAMPLES, example

SNAPSHOTS = Path(__file__).resolve().parents[1] / 'tests/fixtures/split-plans-diagnosis'


@pytest.mark.parametrize('index', range(3))
def test_examples01_to03_entire_response_unchanged(index):
    intake, today, _ = example(EXAMPLES[index])
    expected = json.loads((SNAPSHOTS / f'{index + 1:02}-before.json').read_text(encoding='utf-8'))
    actual = inheritance_split_plans(intake, today=today)
    assert COMPENSATION_NOT_INCLUDED in actual['결과']['가정']

    def without_guidance(value):
        if isinstance(value, dict):
            return {k: without_guidance(v) for k, v in value.items()
                    if k not in {'안내', '근거', '미반영', '미확인', '세액_근거', '이차_계산', '기한별_근거', '기한내신고_판정', '신고기한_확정',
                                 '조건별_납부세액', '이차_조건별_납부세액', '조건별_합계', '금액_기준'}}
        if isinstance(value, list):
            # 가정에 추가된 동일 미반영 안내 한 줄만 제외하고 기존 가정은 계속 묶는다.
            return [without_guidance(v) for v in value if v != COMPENSATION_NOT_INCLUDED]
        if isinstance(value, str):
            # 저장본의 이 안내 문구만 사용자 승인 문구로 맞춘다. 숫자·조치는 그대로 비교한다.
            return value.replace('본인이 동의한 분할이면 문제없지만, 나중에 ', '본인이 동의한 분할이라도 그 동의로 유류분 청구가 막히는지는 변호사 확인이 필요하고, 미달한 상속인은 나중에 ')
        return value

    assert without_guidance(actual) == without_guidance(expected)


def test_example04_current_preserves_all_input_rows_and_all_plans_balance():
    intake, today, expected = example(EXAMPLES[3])
    original = Intake.model_validate(intake).model_dump(mode='json')['상속인별']
    rows = inheritance_split_plans(intake, today=today)['결과']['분할안']
    assert len(rows) == 4
    for plan in rows:
        assert plan['안분_보류'] is None
        assert sum(h['납부할세액'] for h in plan['상속인']) == plan['납부할세액']
        legatee = plan['상속인'][-1]
        assert {k: legatee[k] for k in original[-1]} == original[-1]
    current = next(p for p in rows if p['이름'] == '지금 입력한 몫')
    assert current['납부할세액'] == expected == inheritance_review(intake, today=today)['결과']['세액']['납부할세액']
    assert [{k: h[k] for k in old} for h, old in zip(current['상속인'], original)] == original
    assert [h['납부할세액'] for h in current['상속인']] == [164_180_611, 93_620_391, 69_542_216, 44_550_650]


def test_custom_legal_heir_amounts_fix_legatee_even_when_name_matches_input_plan():
    intake, today, _ = example(EXAMPLES[3])
    plan = {'이름': '지금 입력한 몫', '상속인_몫': [1_400_000_000, 600_000_000, 600_000_000]}
    result = inheritance_split_plans(intake, plans=[plan], today=today)['결과']['분할안'][0]
    assert [h['받는재산'] for h in result['상속인']] == [1_400_000_000, 600_000_000, 600_000_000, 300_000_000]
    assert result['상속인'][-1]['상속재산_취득액'] == 300_000_000
    assert sum(h['납부할세액'] for h in result['상속인']) == result['납부할세액']
    # 사용자 plans는 이름이 같아도 입력값 보존 경로로 바뀌지 않는다.
    assert [h['납부할세액'] for h in result['상속인']] == [163_738_586, 93_430_952, 70_173_680, 44_550_650]


@pytest.mark.parametrize('amounts', [[], [1, 2], [1, 2, 3, 4]])
def test_custom_amounts_require_only_legal_heirs(amounts):
    intake, today, _ = example(EXAMPLES[3])
    with pytest.raises(ValueError, match='법정 상속인 순서.*3개.*수유자는 배열에 포함하지 않으며'):
        inheritance_split_plans(intake, plans=[{'상속인_몫': amounts}], today=today)


def test_specific_legacy_warning_and_separate_citation_dates():
    intake, today, _ = example(EXAMPLES[3])
    out = inheritance_split_plans(intake, today=today)
    assert SPECIFIC_LEGACY_ASSUMPTION in out['미확인']
    assert any(c['내용'] == SPECIFIC_LEGACY_ASSUMPTION for c in out['결과']['확인'])
    basis = [b for b in out['근거'] if b['법령'] == '민법' and b['조항'] == '제1078조']
    assert len(basis) == 1
    assert basis[0]['시행본'] == '2026-03-17'
    assert basis[0]['원문확인일'] == '2026-12-01'
    assert basis[0]['링크'] == 'https://www.law.go.kr/법령/민법/제1078조'
    assert '사용자 제공 확인 기록' in basis[0]['확인방법']
    assert out['기준일']['법령시행본'] == '2025-10-01'
    assert out['기준일']['원문확인일'] == '2026-11-05'
    # 실제 계산 근거를 보존하면서 대습상속 근거도 분할안 봉투에 포함된다(F4).
    versions = {'제1008조': '2026-03-17', '제1115조 ①': '2025-10-01', '제1001조': '2026-03-17'}
    rechecked = {b['조항']: b for b in out['근거'] if b['법령'] == '민법' and b['조항'] in versions}
    assert set(rechecked) == set(versions)
    for article, version in versions.items():
        assert rechecked[article]['시행본'] == version
        assert rechecked[article]['원문확인일'] == '2026-12-01'
        assert rechecked[article]['확인방법'] == RECHECK_METHOD
    assert all(b['시행본'] is None for b in out['근거']
               if b['법령'] == '민법' and b['조항'] not in {'제1078조', *versions})


@pytest.mark.parametrize('gifted_child', [0, 1])
def test_repeated_child_category_preserves_each_gift_in_reserved_share_check(gifted_child):
    intake, today, _ = example(EXAMPLES[0])
    intake['사전증여'] = {'상속인에게_10년': 400_000_000, '증여_과세표준_합계': 300_000_000}
    children = [{'구분': '자녀', '상속재산_취득액': 500_000_000} for _ in range(2)]
    children[gifted_child].update(사전증여_과세가액=400_000_000, 사전증여_과세표준=300_000_000)
    intake['상속인별'] = [{'구분': '배우자', '상속재산_취득액': 1_000_000_000}, *children]
    plan = inheritance_split_plans(intake, plans=[{'배우자_실제상속액': 2_000_000_000}], today=today)['결과']['분할안'][0]
    children_out = plan['상속인'][1:]
    assert [h['사전증여_과세가액'] for h in children_out] == [c.get('사전증여_과세가액', 0) for c in children]
    assert children_out[gifted_child]['받는재산'] == 0
    assert children_out[gifted_child]['유류분_미달'] is False
    assert children_out[1 - gifted_child]['유류분_미달'] is True
    assert plan['유류분_미달자'] == [f'자녀-{2 - gifted_child}']
