import json

import pytest

from scripts.verify_clients import extract_response, judge
from tax_brain_mcp.server import inheritance_review, inheritance_split_plans
from tests.test_envelope import EXAMPLES, example


def test_client_judge_rejects_one_won_difference():
    intake, today, expected = example(EXAMPLES[0])
    baseline = inheritance_review(intake, today=today, markdown=False)
    out = json.loads(json.dumps(baseline))
    out['결과']['세액']['납부할세액'] += 1
    with pytest.raises(ValueError, match='세액 차이'):
        judge(out, baseline, 'inheritance_review', intake, today, expected)


def test_client_judge_does_not_pass_missing_tax():
    intake, today, expected = example(EXAMPLES[3])
    out = inheritance_split_plans(intake, today=today)
    out['결과'] = {'오류': '분할안 입력 검증 실패', '분할안': []}
    difference, status = judge(out, out, 'inheritance_split_plans', intake, today, expected)
    assert difference == '미산출'
    assert status.startswith('미확인')


def test_trace_requires_real_matching_call(tmp_path):
    path = tmp_path / 'trace.jsonl'
    path.write_text('', encoding='utf-8')
    with pytest.raises(ValueError, match='실제 호출 없음'):
        extract_response(path, 'inheritance_intake', {'intake': {}})
    event = {'request': {'id': 1, 'method': 'tools/call', 'params': {'name': 'inheritance_intake', 'arguments': {'intake': {}}}},
             'response': {'id': 1, 'result': {'structuredContent': {'결과': {'실제': True}}}}}
    path.write_text(json.dumps(event), encoding='utf-8')
    assert extract_response(path, 'inheritance_intake', {'intake': {}}) == {'결과': {'실제': True}}
    with pytest.raises(ValueError, match='실제 호출 없음'):
        extract_response(path, 'inheritance_intake', {'intake': {'금융재산': 1}})


def test_payroll_judge_uses_document_expected_values():
    from scripts.verify_clients import PAYROLL_CASES
    from tax_brain_mcp.server import payroll_withholding_tax
    for payroll, expected in PAYROLL_CASES:
        envelope = payroll_withholding_tax(payroll)
        assert judge(envelope, envelope, 'payroll_withholding_tax', payroll, None, expected) == ('0원','통과')
        envelope['결과']['소득세'] += 1
        with pytest.raises(ValueError, match='세액 차이'):
            judge(envelope, envelope, 'payroll_withholding_tax', payroll, None, expected)


def test_insurance_judge_rejects_one_won_even_if_baseline_is_modified():
    from scripts.verify_clients import INSURANCE_CASES
    from tax_brain_mcp.server import employee_insurance_estimate
    tool, intake, expected = INSURANCE_CASES[2]
    envelope = employee_insurance_estimate(intake)
    assert judge(envelope,envelope,tool,intake,None,expected) == ('0원','통과')
    envelope['결과']['보험별']['장기요양']['참고액'] += 10
    with pytest.raises(ValueError, match='보험료 차이'):
        judge(envelope,envelope,tool,intake,None,expected)


def test_client_output_removes_billing_and_session_metadata():
    from scripts.verify_clients import sanitize_client_output
    # Synthetic fixture uses constructor syntax so the publication gate does not
    # mistake test source for a stored client JSON record.
    source = dict(total_cost_usd=1.5,session_id='private-test-id',usage=dict(input_tokens=10),
                  result={'보험료':50350}, nested=json.dumps(dict(cost=2,value=10)))
    result = json.loads(sanitize_client_output(json.dumps(source)))
    assert result == {'result':{'보험료':50350},'nested':json.dumps({'value':10})}
