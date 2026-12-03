"""F1–F7: literal expectations from law_article(as_of=20251001), not engine outputs."""
import json
from datetime import date
from pathlib import Path

import pytest

from tax_brain_mcp.inheritance.schema import Intake, RealEstate
from tax_brain_mcp.inheritance.followups import followups
from tax_brain_mcp.inheritance.report import build_report
from tax_brain_mcp.inheritance.service import deadlines_result, plans_result, review_result
from tests.test_rules_report import M, base_intake

DAY = date(2025, 11, 1)
LAW = '상속세 및 증여세법'


def secured(**over):
    return RealEstate(**dict(가액=100*M, 평가기준='시가', 담보채무=800*M,
        담보유형='저당권', 공동담보=False, 신용보증기관_보증액=0,
        **over))


def test_f1_security_changes_actual_tax():
    it = Intake(상속개시일='2025-10-01', 상속인={'배우자': False, '자녀수': 1},
                부동산=[secured()], 기타재산=2000*M, 채무=800*M)
    rep = build_report(it, DAY)
    assert rep['세액']['상속재산가액'] == 2800*M
    assert rep['세액']['납부할세액'] == 424_860_000


def test_f1_zero_rent_keeps_deposit_even_with_market_price():
    for basis in ['시가', '공시가격']:
        r = RealEstate(가액=100*M, 평가기준=basis, 임대보증금=300*M, 연임대료=0)
        assert r.임대료환산가액 == 300*M
        assert r.평가액 == 300*M


def test_f1_cap_guarantee_joint_and_duplicate():
    r = RealEstate(가액=100*M, 평가기준='시가', 담보채무=800*M, 담보유형='근저당권',
        채권최고액=600*M, 신용보증기관_보증액=100*M, 공동담보=True,
        공동담보_전체가액=400*M, 임대보증금=50*M, 담보채권_임대보증금중복액=20*M)
    assert r.담보특례가액 == 155*M  # (min(800,600)-100) * 100/400 + 50-20
    assert r.평가액 == 155*M


def test_f1_missing_security_details_never_claim_final_value():
    it = base_intake(부동산=[RealEstate(가액=100*M, 평가기준='시가', 담보채무=800*M)])
    out = review_result(it.model_dump(mode='json'), DAY.isoformat(), False)
    assert any('담보' in s and '평가 확정 보류' in s for s in out['미확인'])
    assert any('담보유형' in q['path'] for q in followups(it))


def test_f1_zero_debt_with_joint_flag_and_unknown_total_does_not_crash():
    r = RealEstate(가액=100*M, 임대보증금=300*M, 공동담보=True)
    assert r.평가액 == 300*M


def test_f1_joint_overlap_cannot_reduce_below_known_deposit():
    r = RealEstate(가액=100*M, 평가기준='시가', 담보채무=800*M, 담보유형='저당권',
        신용보증기관_보증액=0, 공동담보=True, 공동담보_전체가액=400*M,
        임대보증금=300*M, 담보채권_임대보증금중복액=300*M)
    assert r.평가액 >= 300*M


@pytest.mark.parametrize('field', ['동거상속인_주택상속', '계속동거', '미성년기간_제외확인'])
def test_f2_explicit_failed_requirement_excludes_deduction(field):
    details = dict(취득자관계='직계비속', 동거상속인_주택상속=True, 계속동거=True, 미성년기간_제외확인=True)
    details[field] = False
    assert base_intake(동거주택=cohab(**details)).to_calc_kwargs()['cohabiting_house'] is None


def test_f6_explicit_zero_and_gift_answer_resolve_question_and_rate():
    def sample(gift):
        return base_intake(기타재산=5000*M, 상속인=dict(배우자=True, 자녀수=1, 세대생략_상속액=1500*M,
            세대생략_미성년=[dict(상속유증액=1500*M, 사전증여_재산가액=gift)]))
    for gift, rate in [(0, 0.3), (500*M, 0.3), (600*M, 0.4)]:
        it = sample(gift)
        assert not any(q['path'].endswith('사전증여_재산가액') for q in followups(it))
        row = build_report(it, DAY)['계산내역']['세대생략할증_내역'][0]
        assert row['할증율'] == rate


def cohab(**over):
    return dict(가액=600*M, 동거10년이상=True, 상속인_무주택=True, 일세대일주택=True, **over)


def test_f2_sole_spouse_is_ineligible():
    it = base_intake(상속인={'배우자': True}, 동거주택=cohab())
    assert it.to_calc_kwargs()['cohabiting_house'] is None


@pytest.mark.parametrize('missing', ['취득자관계', '동거상속인_주택상속', '계속동거', '미성년기간_제외확인'])
def test_f2_each_new_fact_is_required(missing):
    details = dict(취득자관계='직계비속', 동거상속인_주택상속=True, 계속동거=True, 미성년기간_제외확인=True)
    details.pop(missing)
    it = base_intake(동거주택=cohab(**details))
    assert it.to_calc_kwargs()['cohabiting_house'] is None
    assert any(q['path'] == '동거주택.' + missing for q in followups(it))


@pytest.mark.parametrize('relation', ['직계비속', '대습상속한 직계비속의 배우자'])
def test_f2_qualified_acquirer(relation):
    it = base_intake(동거주택=cohab(취득자관계=relation, 동거상속인_주택상속=True, 계속동거=True, 미성년기간_제외확인=True))
    assert it.to_calc_kwargs()['cohabiting_house']['value'] == 600*M


@pytest.mark.parametrize('resident,deceased,heirs,filing,acquisition', [
    (True, True, False, '2026-07-31', '2026-04-30'),
    (True, False, True, '2026-07-31', '2026-07-31'),
    (False, False, False, '2026-04-30', '2026-04-30'),
])
def test_f3_foreign_address_independent_of_residency(resident, deceased, heirs, filing, acquisition):
    d = dict(상속개시일='2025-10-01', 거주자=resident, 피상속인_외국주소=deceased, 상속인={'외국주소_있음': heirs})
    out = deadlines_result(d, DAY.isoformat())
    rows = {x['id']: x for x in out['결과']['항목']}
    assert rows['filing']['날짜'] == filing
    assert rows['acq_tax']['날짜'] == acquisition
    if resident:
        assert review_result(d, DAY.isoformat(), False)['결과']['신고기한'] == filing


def test_f3_unknown_address_is_question_and_caveat():
    it = Intake(상속개시일='2025-10-01', 거주자=False)
    assert {'피상속인_외국주소', '상속인.외국주소_있음'} <= {q['path'] for q in followups(it)}
    assert any('주소 미확인' in s for s in deadlines_result(it.model_dump(mode='json'), DAY.isoformat())['미확인'])


def test_f4_plan_calculations_keep_their_evidence():
    path = next(Path('docs/examples').glob('04*.입력.json'))
    out = plans_result(json.loads(path.read_text(encoding='utf-8')), None, '2025-11-04')
    articles = {x['조항'].split()[0] for x in out['근거'] if x['법령'] == LAW}
    assert {'제26조', '제27조', '제28조', '제69조'} <= articles
    for row in out['결과']['분할안']:
        assert row['근거'] and row['세액_근거']['납부할세액']
        if row['이차_납부할세액'] is not None:
            assert row['이차_계산']['근거']


def test_f4_schedule_specific_sources():
    out = deadlines_result({'상속개시일':'2025-10-01'}, DAY.isoformat())
    sources = {(x['법령'], x['조항']) for x in out['근거']}
    assert (LAW, '제71조 ②1호나목') in sources
    assert ('민법', '제921조') in sources


def test_f4_ruling_metadata_and_unverified_full_text():
    it = base_intake(추정상속=[dict(kind='인출', window=1, amount=600*M, unexplained=400*M, 종류='현금예금유가증권')])
    out = review_result(it.model_dump(mode='json'), DAY.isoformat(), False)
    basis = next(b for b in out['근거'] if '1554' in b['조항'])
    assert basis['종류'] == '해석례' and basis['회신일'] == '2022-12-21'
    assert '010000000000555101' in basis['링크'] and '미확인' in basis['확인범위']


def test_f5_credit_guidance_includes_all_adjustments():
    out = deadlines_result({'상속개시일':'2025-10-01'}, DAY.isoformat())
    text = next(x['설명'] for x in out['결과']['항목'] if x['id'] == 'filing')
    assert all(word in text for word in ['세대생략', '징수유예', '공제·감면', '3%'])
    assert '산출세액의 3%' not in text


def test_f6_missing_personal_gift_is_not_confirmed_zero():
    it = base_intake(상속인=dict(배우자=True, 자녀수=1, 세대생략_상속액=1500*M,
        세대생략_미성년=[dict(상속유증액=1500*M)]))
    assert it.상속인.세대생략_미성년[0].사전증여_재산가액 is None
    q = next(q for q in followups(it) if q['path'].endswith('사전증여_재산가액'))
    assert '상속·유증액 + 본인의 합산 사전증여' in q['설명']
    out = review_result(it.model_dump(mode='json'), DAY.isoformat(), False)
    assert any('본인 사전증여 미확인' in s for s in out['미확인'])


def test_f7_year_table_article18_has_no_paragraph():
    data = json.loads(Path('tax_brain_mcp/vendor/upstage_calc/data/rules.json').read_text(encoding='utf-8'))
    refs = [b for x in data['항목'] for b in x.get('근거', []) if b[1] == '제18조']
    assert refs and all(b[2] == '' for b in refs)


def test_unverified_spouse_deadline_and_presumed_cap_are_flagged_without_changing_logic():
    it = base_intake(상속개시일=date(2025,5,10), 추정상속=[dict(kind='인출', window=1, amount=600*M, unexplained=400*M)])
    out = deadlines_result(it.model_dump(mode='json'), DAY.isoformat())
    row = next(x for x in out['결과']['항목'] if x['id']=='spouse_split')
    assert row['날짜'] == '2026-08-31' and '미확인' in row['비고']
    out = review_result(it.model_dump(mode='json'), DAY.isoformat(), False)
    assert any('추정상속재산' in s and '배우자공제 한도' in s and '미확인' in s for s in out['미확인'])
