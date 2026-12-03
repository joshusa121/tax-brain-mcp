import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from tax_brain_mcp.envelope import EvidenceEnvelope, envelop
from tax_brain_mcp.inheritance.constants import LAW_CHECKED_DATE, LAW_VERSION
from tax_brain_mcp.inheritance.legal_wording import COMPENSATION_NOT_INCLUDED
from tax_brain_mcp.inheritance.report import DISCLAIMER, NOT_INCLUDED, SCOPE
from tax_brain_mcp.server import inheritance_deadlines, inheritance_intake, inheritance_review, inheritance_split_plans

EXAMPLES = sorted((Path(__file__).resolve().parents[1] / 'docs/examples').glob('*.입력.json'))
TOOLS = [inheritance_intake, inheritance_review, inheritance_deadlines, inheritance_split_plans]


def example(path):
    intake = json.loads(path.read_text(encoding='utf-8'))
    report = path.with_name(path.name.replace('.입력.json', '.보고서.md')).read_text(encoding='utf-8')
    today = re.search(r'판정 기준일: (\d{4}-\d{2}-\d{2})', report).group(1)
    payable = int(re.search(r'\| 납부할세액 \| ([\d,]+)원', report).group(1).replace(',', ''))
    return intake, today, payable


@pytest.mark.parametrize('path', EXAMPLES, ids=lambda p: p.name[:2])
@pytest.mark.parametrize('tool', TOOLS, ids=lambda f: f.__name__)
def test_all_example_envelopes(path, tool, monkeypatch):
    import socket
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **k: pytest.fail('network call'))
    intake, today, payable = example(path)
    out = tool(intake) if tool is inheritance_intake else tool(intake, today=today)
    EvidenceEnvelope.model_validate(out)
    assert out['근거']
    assert out['기준일']['사실기준일'] == intake['상속개시일']
    assert out['기준일']['법령시행본'] == LAW_VERSION
    assert out['기준일']['원문확인일'] == LAW_CHECKED_DATE
    assert out['기준일']['응답일']
    if tool is not inheritance_intake:
        assert out['기준일']['응답일'] == today
    if tool in {inheritance_review, inheritance_split_plans}:
        for payload in [out, out['결과']]:
            assert payload['안내'] == DISCLAIMER
            assert payload['미반영'] == (NOT_INCLUDED + [COMPENSATION_NOT_INCLUDED]
                                      if tool is inheritance_split_plans else NOT_INCLUDED)
            assert payload['적용범위'] == SCOPE
    if tool is inheritance_review:
        assert out['결과']['세액']['납부할세액'] == payable


@pytest.mark.parametrize('field', ['근거', '법령시행본', '원문확인일', '응답일'])
@pytest.mark.parametrize('empty', ['', None, ' '])
def test_empty_required_evidence_fails(field, empty):
    out = inheritance_intake()
    if field == '근거':
        out[field] = []
    else:
        out['기준일'][field] = empty
    with pytest.raises(ValidationError):
        EvidenceEnvelope.model_validate(out)


def test_empty_basis_cannot_be_fabricated():
    from datetime import date
    with pytest.raises(ValidationError):
        envelop({'오류': '근거 없는 원본 오류'}, fact=None, today=date.today())


def test_original_calculation_error_without_basis_is_rejected():
    # 잘못된 공제 합계는 봉투 생성 전 입력 경계에서 한국어 오류로 거부한다.
    with pytest.raises(ValidationError, match=r'입력 오류[\s\S]*사전증여.증여재산공제_합계.*사전증여재산가액 합계 이하여야 합니다'):
        inheritance_review({'상속개시일': LAW_VERSION, '사전증여': {'증여재산공제_합계': 1}})


def test_initial_partial_and_completed_intake():
    out = inheritance_intake()
    assert out['기준일']['사실기준일'] is None
    assert '상속개시일 미입력' in out['미확인']
    assert out['결과']['질문'][0]['path'] == '상속개시일'
    partial = inheritance_intake({'간주상속재산': 100})
    assert partial['결과']['질문'][0]['path'] == '상속개시일'
    assert any(q['id'] == '보험수령인' for q in partial['결과']['질문'])
    completed = inheritance_intake({'상속개시일': LAW_VERSION, '피상속인_외국주소': False, '상속인': {'외국주소_있음': False}})
    assert completed['결과']['질문'] == []
    assert completed['근거']  # 신고기한 입력기준 자체의 원본 근거


@pytest.mark.parametrize('tool', TOOLS, ids=lambda f: f.__name__)
def test_amendments_warning(tool):
    out = tool({'상속개시일': '2026-01-01'})
    assert f'법령시행본({LAW_VERSION}) 이후 개정 여부' in out['미확인']


def test_guidance_and_other_laws_are_not_falsely_verified():
    out = inheritance_deadlines({'상속개시일': LAW_VERSION})
    guidance = [b for b in out['근거'] if b['종류'] == '안내']
    assert len(guidance) == 2
    assert all(b['링크'] is None and b['원문확인일'] is None for b in guidance)
    assert any('민법 개정 상태 미확인' in x for x in out['미확인'])
    assert len(out['근거']) == len({(b['법령'], b['조항']) for b in out['근거']})


def test_invalid_intake_and_date_raise():
    with pytest.raises(ValidationError):
        inheritance_intake({'상속개시일': 'not-a-date'})
    with pytest.raises(ValidationError):
        inheritance_review({})
    with pytest.raises(ValueError):
        inheritance_review({'상속개시일': LAW_VERSION}, today='bad')


def test_example04_input_plan_preserves_report_tax():
    intake, today, _ = example(EXAMPLES[3])
    out = inheritance_split_plans(intake, today=today)
    assert '오류' not in out['결과']
    current = next(p for p in out['결과']['분할안'] if p['이름'] == '지금 입력한 몫')
    assert current['납부할세액'] == 371_893_868
    assert [h['납부할세액'] for h in current['상속인']] == [164_180_611, 93_620_391, 69_542_216, 44_550_650]
