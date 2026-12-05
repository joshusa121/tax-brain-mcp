"""월별 경계·공식 고정 예제·미확인 정책·vendor 보존 검증."""
from fractions import Fraction
import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from tax_brain_mcp.insurance.evidence import InsuranceEnvelope, sources
from tax_brain_mcp.insurance.rules import ENGINE
from tax_brain_mcp.server import employee_insurance_estimate as estimate, employee_insurance_rules as rules
from tax_brain_mcp.vendor.openhago_withholding import insurance as vendor


def inputs(base=2004800, month='2026-10'):
    return {'보험월': month, '가입부과': dict.fromkeys(('국민연금', '건강보험', '장기요양', '고용보험', '산재보험'), '가입'),
            '연금기준소득월액': base, '연금적용월': month, '건강보수월액': base, '건강적용월': month, '고용지급보수': base}


def amounts(r):
    return tuple(v['참고액'] for v in r['결과']['보험별'].values())


def test_official_nps_example():
    r = estimate(inputs(1060000))
    assert r['결과']['보험별']['국민연금']['참고액'] == 50350
    InsuranceEnvelope.model_validate(r)
    assert r['기준일']['사실기준일'] == '2026-10-01'
    assert all(b['링크'] and b['원문확인일'] == '2026-12-03' for b in r['근거'])
    assert not any('상속' in s for s in r['미확인'])


def test_official_calculator_observation_and_november_difference():
    assert amounts(estimate(inputs())) == (95190, 72070, 9470, 18040, 0)
    for month in ('2026-11', '2026-12'):
        r = estimate(inputs(month=month))
        assert amounts(r) == (95190, 72070, 9460, 18040, 0)
        assert any('10원 차이' in s for s in r['미확인'])
        care = next(b for b in r['근거'] if b['법령'] == '노인장기요양보험법' and b['조항'] == '제9조')
        assert care['시행본'] == '2026-11-27'


@pytest.mark.parametrize('base,h,c,e', [
    (2000496,71910,9440,18000), (2002652,71990,9450,18020),
    (2002752,71990,9450,18020), (2006917,72140,9470,18060), (2013212,72370,9500,18110),
])
def test_frozen_upstream_official_observations(base,h,c,e):
    r = amounts(estimate(inputs(base)))
    assert r[1:4] == (h,c,e)


@pytest.mark.parametrize('month,base,expected', [
    ('2026-06',0,19000), ('2026-07',0,19470),
    ('2026-06',6370001,302570), ('2026-07',6590001,313020),
    ('2026-06',6370000,302570), ('2026-07',6590000,313020),
    ('2026-06',6369999,302520), ('2026-07',6589999,312970),
    ('2026-06',399999,19000), ('2026-06',400001,19000),
    ('2026-07',409999,19470), ('2026-07',410001,19470),
    ('2026-01',1060999,50350), ('2026-01',1061000,50390),
])
def test_pension_boundaries(month,base,expected):
    assert estimate(inputs(base,month))['결과']['보험별']['국민연금']['참고액'] == expected


@pytest.mark.parametrize('month', [f'2026-{m:02}' for m in range(1,13)])
def test_all_months_and_exact_vendor_values(month):
    p = inputs(month=month)
    r = estimate(p)
    assert set(r) == {'결과','근거','기준일','미확인','미반영','적용범위','안내'}
    expected = {'국민연금':vendor.pension(2004800,month),'건강보험':vendor.health(2004800),
                '장기요양':vendor.care(72070,month),'고용보험':vendor.employment(2004800)}
    for name, value in expected.items():
        stages = r['결과']['보험별'][name]['단계별값']
        for key, original in value.items():
            assert stages[key] == ({'분자':original.numerator,'분모':original.denominator} if isinstance(original,Fraction) else original)
    assert '합계' not in r['결과'] and '실수령액' not in r['결과']
    assert r['결과']['법령별시행본']


def test_health_caps_and_ten_won_boundary():
    for base in (0,1,280389,280390,280391):
        assert estimate(inputs(base))['결과']['보험별']['건강보험']['참고액'] == 10080
    assert estimate(inputs(127725730))['결과']['보험별']['건강보험']['참고액'] == 4591730
    for base in (127725731,127725732,10**12):
        assert estimate(inputs(base))['결과']['보험별']['건강보험']['참고액'] == 4591740
    assert vendor.health(2002781)['after'] == 71990
    assert vendor.health(2002782)['after'] == 72000


def test_unknown_not_zero_and_notice_does_not_certify():
    r = estimate({'보험월':'2026-11','고지액':{'고용보험':18040,'장기요양':9470}})
    for name in ('국민연금','건강보험','장기요양','고용보험'):
        assert r['결과']['보험별'][name]['참고액'] is None
    assert r['결과']['보험별']['산재보험']['참고액'] == 0
    assert r['결과']['보험별']['장기요양']['고지액차이'] is None
    p = inputs(month='2026-11')
    p['고지액'] = {'고용보험':18040,'장기요양':9470}
    r = estimate(p)
    assert r['결과']['보험별']['장기요양']['고지액차이'] == 10
    assert any('U7' in s for s in r['미확인'])
    assert any('10원 차이' in s for s in r['미확인'])


def test_excluded_status_and_missing_decision():
    r = estimate({'보험월':'2026-01','가입부과':{'국민연금':'비가입','고용보험':'부과제외'}})
    assert r['결과']['보험별']['국민연금']['참고액'] == 0
    assert r['결과']['보험별']['고용보험']['참고액'] == 0
    assert r['결과']['보험별']['건강보험']['참고액'] is None
    p = inputs()
    del p['건강적용월']
    r = estimate(p)
    assert r['결과']['보험별']['건강보험']['참고액'] is None
    assert r['결과']['보험별']['장기요양']['참고액'] is None


@pytest.mark.parametrize('change', [{'보험월':'2027-01'},{'보험월':'2025-12'},
                                  {'근로자유형':'예술인'},{'예외':['휴직']},{'지급일':'2026-11-01'}])
def test_out_of_scope_does_not_call_engine(change, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError('unsupported input reached vendor')
    monkeypatch.setattr(vendor,'pension',fail)
    p = inputs()
    p.update(change)
    if '보험월' in change:
        p['연금적용월'] = p['건강적용월'] = p['보험월']
    r = estimate(p)
    assert r['결과']['계산지원'] is False and r['결과']['오류']
    assert '보험별' not in r['결과']


@pytest.mark.parametrize('change', [{'보험월':'2026-1'}, {'보험월':'2026-13'}, {'보험월':'0000-01'},
                                  {'연금기준소득월액':True},{'건강보수월액':1.5},{'고용지급보수':-1},
                                  {'고지액':{'고용보험':'100'}},{'연금적용월':'2026-11'},
                                  {'잘못된칸':1},{'가입부과':{'고용보험':True}}])
def test_invalid_inputs(change):
    with pytest.raises(ValidationError):
        estimate({**inputs(),**change})


def test_conflicting_health_and_care():
    p = inputs()
    p['가입부과']['건강보험'] = '비가입'
    with pytest.raises(ValidationError):
        estimate(p)


def test_rules_and_preparation():
    r = rules({'보험월':'2026-06','선택보험':['국민연금']})
    assert list(r['결과']['보험별']) == ['국민연금']
    assert r['결과']['보험별']['국민연금']['한도적용기간'] == ['2025-07','2026-06']
    r = rules({'보험월':'2027-07'})
    assert r['결과']['계산지원'] is False
    assert r['결과']['보험별']['국민연금']['근로자요율'] == '5%'
    assert r['결과']['보험별']['장기요양']['요율상태'] == '공식발표'
    assert '미확인' in r['결과']['보험별']['장기요양']['공포상태']
    assert '입력스키마' in r['결과']
    assert len(sources()['월별']) == 13


def test_vendor_bytes():
    root = Path(vendor.__file__).parent
    assert hashlib.sha256((root/'insurance.py').read_bytes()).hexdigest() == ENGINE['SHA256']
    assert hashlib.sha256((root/'withholding.py').read_bytes()).hexdigest() == '0ff8aa383d81d8db245a445d6b25ffa594b03885facac5893af2a3d5fc14aa6a'
    assert hashlib.sha256((root/'LICENSE').read_bytes()).hexdigest() == 'cce0820678dd8dcea9410d7d701f1666d6282636de20641fa92d76ca4371a1c1'
