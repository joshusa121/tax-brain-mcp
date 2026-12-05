"""첫 독립 검증(v0.4-independent)의 중요 오류 F01~F09가 각각 회귀 시험으로 남아 있는지의 대응표(살아 있는 점검).

각 F에 대해 (1) 대응 시험 함수가 실제로 존재하고, (2) 보고서의 재현 입력이 고정 입력에 있으며, (3) 그 입력을 지금 다시 돌려도
보고서가 지적한 증상(원래의 잘못된 응답)이 나오지 않는지 직접 확인한다. 같은 표는 docs/verify/v0.4-gift.md에 있다.
"""
import importlib

import pytest

from tests.test_gift_independent import ARGS, args, drafts, path, run, schedule
from tax_brain_mcp.gift.service import deadlines_result

# F → (재현 입력 키, 대응 시험 [모듈:함수])
MAP = {
    'F01': (['X12'], ['test_gift_independent:test_f01_2016_gift_does_not_get_2024_marriage_deduction_or_current_credit_rate',
                      'test_gift_independent:test_f01_report_credit_rate_follows_gift_date',
                      'test_gift_independent:test_f01_before_2016_09_01_everything_is_unconfirmed',
                      'test_gift_independent:test_f01_rule_specific_start_dates',
                      'test_gift_independent:test_f01_deadlines_before_rule_start_have_no_dates',
                      'test_gift_independent:test_f01_aggregate_exemption_list_is_only_known_from_2022']),
    'F02': (['X03', 'X16'], ['test_gift_independent:test_f02_marriage_deduction_is_not_applied_to_excluded_assets',
                             'test_gift_independent:test_f02_question_text_matches_the_statute']),
    'F03': (['E23a', 'E23b'], ['test_gift_independent:test_f03_known_kin_values_are_passed_even_when_out_of_range']),
    'F04': (['X02'], ['test_gift_independent:test_f04_d4_uses_first_marriage_deduction_gift_date']),
    'F05': (['X01'], ['test_gift_independent:test_f05_all_tax_deadlines_use_the_same_holiday_function']),
    'F06': (['X05', 'E02', 'E06'], ['test_gift_independent:test_f06_unknown_priors_are_not_filled_with_zero',
                                    'test_gift_independent:test_f06_boundary_cases_are_not_confirmed',
                                    'test_gift_independent:test_f06_every_callable_draft_is_complete']),
    'F07': (['X18'], ['test_gift_independent:test_f07_valuation_is_split_per_asset',
                      'test_gift_independent:test_f07_debts_need_an_owning_asset_when_several_assets']),
    'F08': (['X10'], ['test_gift_independent:test_f08_unmarried_step_parent_is_not_sent_as_lineal']),
    'F09': (['X13'], ['test_gift_independent:test_f09_edge_gifts_do_not_confirm_aggregate_or_deduction_values']),
}


@pytest.mark.parametrize('finding', sorted(MAP))
def test_each_finding_has_existing_regression_tests_and_fixture_inputs(finding):
    keys, tests = MAP[finding]
    assert tests, finding
    for ref in tests:
        module, name = ref.split(':')
        assert callable(getattr(importlib.import_module(f'tests.{module}'), name, None)), ref
    for key in keys:
        assert key in ARGS and ARGS[key]['args'], key


def symptom(finding):
    """보고서가 지적한 원래의 잘못된 응답이 나타나면 사유를 돌려준다. 없으면 None."""
    if finding == 'F01':
        r = run('X12')
        if path(r, 'G09')['상태'] == '해당' or any('marriage_birth' in t['입력초안'] for t in r['결과']['외부도구']):
            return '2016 증여에 혼인공제 적용'
        if '신고세액공제 3%' in path(r, 'G12')['이유']:
            return '2016 증여에 신고세액공제 3%'
    if finding == 'F02':
        for key in ('X03', 'X16'):
            r = run(key)
            if path(r, 'G09')['상태'] == '해당' or '잔여한도_입력기준' in path(r, 'G09'):
                return f'{key}: 적용 배제 재산에 혼인공제'
    if finding == 'F03':
        tax = drafts(run('E23b'), 'gift_tax')[0]['입력초안']
        if 'kin_type' not in tax or 'kin_degree' not in tax:
            return '기타친족 구분·촌수 누락'
    if finding == 'F04':
        a = args('X02')
        if schedule(deadlines_result(a['gift'], a['today']))['D4']['날짜'] == '2029-04-02':
            return 'D4가 이번 증여일 기준(2029-04-02)'
    if finding == 'F05':
        if schedule(run('X01'))['D6']['날짜'] == '2026-05-31':
            return 'D6 휴일 미연장(2026-05-31)'
    if finding == 'F06':
        for key in ('X05', 'E02', 'E06'):
            tax = drafts(run(key), 'gift_tax')[0]
            if tax['호출가능'] is True or tax['입력초안'].get('marriage_birth_used') == 0:
                return f'{key}: 미확인을 확정 입력으로 전달'
    if finding == 'F07':
        r = run('X18')
        vals = drafts(r, 'inheritance_gift_valuation')
        if len(vals) != 2 or 'gift_value' in drafts(r, 'gift_tax')[0]['입력초안']:
            return '다수 재산 평가를 한 호출로 덮어씀'
    if finding == 'F08':
        tax = drafts(run('X10'), 'gift_tax')[0]
        if tax['입력초안'].get('relation') == '직계존속' or tax['호출가능'] is True:
            return '사실혼 계부를 직계존속으로 전달'
    if finding == 'F09':
        tax = drafts(run('X13'), 'gift_tax')[0]
        if 'prior_gifts_same_donor' in tax['입력초안'] or 'prior_deduction_used' in tax['입력초안'] or tax['호출가능'] is True:
            return '경계 증여의 합산·공제를 확정 전달'
    return None


@pytest.mark.parametrize('finding', sorted(MAP))
def test_original_symptom_is_absent_when_the_report_input_is_replayed(finding):
    assert symptom(finding) is None
