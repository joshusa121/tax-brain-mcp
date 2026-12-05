import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tax_brain_mcp import server
from tax_brain_mcp.inheritance.legal_wording import COMPENSATION_NOT_INCLUDED, RECHECK_METHOD
from tests.test_envelope import EXAMPLES, TOOLS, example

SIMPLE = {'상속개시일': '2025-10-01', '금융재산': 2_000_000_000, '상속인': {'배우자': True, '자녀수': 2}}


@pytest.mark.parametrize('tool', TOOLS)
@pytest.mark.parametrize('bad,path,suggestion', [
    ({'금융자산': 2_000_000_000}, '금융자산', '금융재산'),
    ({'상속인': {'자녀수수': 2}}, '상속인.자녀수수', '자녀수'),
    ({'부동산': [{'가액': 1, '담보채무액': 2}]}, '부동산.0.담보채무액', '담보채무'),
])
def test_f1_unknown_paths_and_suggestions(tool, bad, path, suggestion):
    with pytest.raises(ValueError) as error:
        tool({'상속개시일': '2025-10-01', **bad})
    assert path in str(error.value) and f'→ {suggestion}?' in str(error.value)


@pytest.mark.parametrize('resident', [True, False])
def test_f1_unknown_plan_field(resident):
    with pytest.raises(ValueError, match='plans.0.상속인_몫액.*→ 상속인_몫'):
        server.inheritance_split_plans({**SIMPLE, '거주자': resident}, plans=[{'상속인_몫액': [1, 1, 1]}])


@pytest.mark.parametrize('plan', [
    {'배우자_실제상속액': -1},
    {'상속인_몫': [1, 1, 1]},
    {'상속인_몫': [4_000_000_000, 0, 0]},
    {'상속인_몫': [2_000_000_000]},
])
def test_f3_nonresident_invalid_plans_are_mcp_input_errors(plan):
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'],
                                       env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                response = await session.call_tool('inheritance_split_plans', {
                    'intake': {**SIMPLE, '거주자': False}, 'plans': [plan], 'today': '2026-12-01'})
                assert response.isError
                assert '적용범위 밖' not in response.content[0].text
    asyncio.run(run())


def test_f1_rejects_before_calculation(monkeypatch):
    from tax_brain_mcp.inheritance import service
    def forbidden(*args, **kwargs):
        pytest.fail('모르는 칸을 포함한 입력으로 계산을 호출함')
    monkeypatch.setattr(service, 'build_report', forbidden)
    monkeypatch.setattr(service, 'split_plans', forbidden)
    with pytest.raises(ValueError):
        server.inheritance_review({**SIMPLE, '금융자산': 1})
    with pytest.raises(ValueError):
        server.inheritance_split_plans(SIMPLE, plans=[{'틀린칸': 1}])


def test_f3_valid_input_internal_reconstruction_failure_has_envelope(monkeypatch):
    from tax_brain_mcp.inheritance import service
    from tax_brain_mcp.inheritance.schema import Intake
    def failed(*args, **kwargs):
        Intake.model_validate({'상속개시일': '잘못된 내부 날짜'})
    monkeypatch.setattr(service, 'split_plans', failed)
    out = server.inheritance_split_plans(SIMPLE)
    assert '내부 계산 입력 재구성 실패' in out['결과']['오류']
    assert out['미확인'] and out['근거']


@pytest.mark.parametrize('tool', TOOLS)
@pytest.mark.parametrize('bad', [
    {'상속인': {'미성년자녀_나이': [-1]}},
    {'상속인': {'장애인_기대여명': [-1]}},
    {'동거주택': {'가액': 1, '담보채무': 2}},
    {'사전증여': {'증여재산공제_합계': 1}},
])
def test_f3_invalid_values_rejected_by_every_tool(tool, bad):
    with pytest.raises(ValueError):
        tool({**SIMPLE, **bad})


@pytest.mark.parametrize('amounts,actual', [([1, 1, 1], 3), ([4_000_000_000, 0, 0], 4_000_000_000)])
def test_f2_reproduction_sum_error(amounts, actual):
    with pytest.raises(ValueError) as error:
        server.inheritance_split_plans(SIMPLE, plans=[{'상속인_몫': amounts}])
    assert f'기대 합계 {2_000_000_000:,}원' in str(error.value)
    assert f'입력 합계 {actual:,}원' in str(error.value)
    assert f'차이 {actual-2_000_000_000:+,}원' in str(error.value)


@pytest.mark.parametrize('amount', [-1, 2_000_000_001])
def test_f2_spouse_bounds(amount):
    with pytest.raises(ValueError, match='배우자_실제상속액.*2,000,000,000원'):
        server.inheritance_split_plans(SIMPLE, plans=[{'배우자_실제상속액': amount}])


def test_f2_exact_sum_with_fixed_legatee():
    intake, today, _ = example(EXAMPLES[3])
    base = server.inheritance_split_plans(intake, today=today)['결과']['분할가능_순재산']
    amounts = [base - 1_200_000_000, 600_000_000, 600_000_000]
    out = server.inheritance_split_plans(intake, plans=[{'상속인_몫': amounts}], today=today)
    p = out['결과']['분할안'][0]
    assert p['상속인'][-1]['상속재산_취득액'] == 300_000_000
    assert sum(x['납부할세액'] for x in p['상속인']) == p['납부할세액']


@pytest.mark.parametrize('index', range(4))
def test_builtins_and_review_tax_unchanged(index):
    intake, today, expected = example(EXAMPLES[index])
    before = json.loads((Path(__file__).parents[1] / f'tests/fixtures/followup3/{index+1:02}-before.json').read_text(encoding='utf-8'))
    out = server.inheritance_split_plans(intake, today=today)
    # v0.2.1의 근거 연결·미확인 필드만 제외. 기존 개인 행·세액·2차 상속 금액은 그대로 비교한다.
    added = {'근거', '세액_근거', '이차_계산', '미확인', '기한별_근거', '기한내신고_판정', '신고기한_확정', '조건별_납부세액', '이차_조건별_납부세액', '조건별_합계', '금액_기준'}
    assert [{k: v for k, v in row.items() if k not in added} for row in out['결과']['분할안']] == before['결과']['분할안']
    assert server.inheritance_review(intake, today=today)['결과']['세액']['납부할세액'] == expected
    if index == 3:
        p = next(p for p in out['결과']['분할안'] if p['이름'] == '지금 입력한 몫')
        assert [x['납부할세액'] for x in p['상속인']] == [164_180_611, 93_620_391, 69_542_216, 44_550_650]


def test_f3_stdio_error_contract():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'], env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                cases = [('inheritance_review', {'intake': d}) for d in [
                    {}, {**SIMPLE, '금융재산': -1}, {**SIMPLE, '금융자산': 1},
                    {**SIMPLE, '사전증여': {'증여재산공제_합계': 1}}]]
                cases += [('inheritance_split_plans', {'intake': SIMPLE, 'plans': [p]}) for p in [
                    {'상속인_몫': []}, {'상속인_몫': [1, 1, 1]}, {'상속인_몫': [-1, 1, 1]},
                    {'배우자_실제상속액': -1}, {'틀린칸': 0}]]
                for tool, args in cases:
                    result = await session.call_tool(tool, args)
                    assert result.isError, (tool, args)
                    assert any('입력' in c.text or '원' in c.text or '적어야' in c.text for c in result.content)
                for tool in ['inheritance_review', 'inheritance_split_plans']:
                    result = await session.call_tool(tool, {'intake': {**SIMPLE, '거주자': False}})
                    assert not result.isError
                    out = result.structuredContent or json.loads(result.content[0].text)
                    assert out['결과']['오류'] and out['미확인'] and out['근거']
                result = await session.call_tool('inheritance_split_plans', {'intake': {'상속개시일': '2025-10-01'}})
                assert not result.isError
                out = result.structuredContent or json.loads(result.content[0].text)
                assert out['결과']['오류']
    asyncio.run(run())


@pytest.mark.parametrize('tool', TOOLS)
@pytest.mark.parametrize('day,expected', [('2025-09-30', True), ('2025-10-01', False)])
def test_d_past_law_version_boundary(tool, day, expected):
    out = tool({'상속개시일': day})
    note = '상속개시일이 법령시행본(2025-10-01)보다 앞섬: 점검 문구와 당시 시행 조문의 차이 미확인'
    assert (note in out['미확인']) == expected


@pytest.mark.parametrize('day,modern', [('2025-12-31', False), ('2026-01-01', True)])
def test_e_r17_boundary(day, modern):
    intake, _, _ = example(EXAMPLES[3]); intake['상속개시일'] = day
    out = server.inheritance_review(intake, today=day, markdown=False)
    text = next(x['내용'] for x in out['결과']['점검'] if x['id'] == 'R17')
    assert ('상속인의 배우자' in text) == modern
    basis = next(b for b in out['근거'] if b['법령'] == '상속세 및 증여세법' and b['조항'] == '제3조의2 ②')
    assert basis['시행본'] == ('2026-01-01' if modern else '2025-10-01')
    assert basis['원문확인일'] == '2026-12-01' and basis['확인방법'] == RECHECK_METHOD


@pytest.mark.parametrize('day,loss,current', [('2024-04-24', False, False), ('2024-04-25', True, False),
                                           ('2026-03-16', True, False), ('2026-03-17', True, True)])
def test_e_r09_boundaries(day, loss, current):
    intake, _, _ = example(EXAMPLES[3]); intake['상속개시일'] = day
    out = server.inheritance_review(intake, today=day, markdown=False)
    text = next(x['내용'] for x in out['결과']['점검'] if x['id'] == 'R09')
    assert ('제1004조의2 상속권 상실' in text) == loss
    assert ('제1004조 결격 또는' in text) == current
    if loss and not current:
        assert '부칙 적용·가정법원 선고 등 요건 확인 필요' in text


@pytest.mark.parametrize('day,modern', [('2026-03-16', False), ('2026-03-17', True)])
def test_e_claim_boundary(day, modern):
    out = server.inheritance_split_plans({**SIMPLE, '상속개시일': day}, today=day)
    text = ' '.join(x['내용'] for x in out['결과']['확인'])
    assert ('가액의 지급을 청구할 수 있고 청구한 날부터 이자가 붙는다' in text) == modern
    assert ('반환을 청구할 수 있다' in text) == (not modern)
    claim = ('가액의 지급을 청구할 수 있고 청구한 날부터 이자가 붙는다'
             if modern else '반환을 청구할 수 있다')
    sentence = ('본인이 동의한 분할이라도 그 동의로 유류분 청구가 막히는지는 변호사 확인이 필요하고, '
                f'미달한 상속인은 나중에 {claim}.')
    checks = [x for x in out['결과']['확인'] if '유류분에 미달할 수 있다' in x['제목']]
    assert checks and all(x['내용'].endswith(sentence) for x in checks)
    assert '본인이 동의한 분할이면 문제없지만' not in text
    basis = next(b for b in out['근거'] if b['조항'] == '제1115조 ①')
    assert basis['시행본'] == ('2026-03-17' if modern else '2025-10-01')


@pytest.mark.parametrize('day,applies', [('2024-04-24', False), ('2024-04-25', True)])
def test_e_compensation_boundary(day, applies):
    out = server.inheritance_split_plans({**SIMPLE, '상속개시일': day}, today=day)
    for items in [out['미반영'], out['결과']['미반영'], out['결과']['가정']]:
        assert (COMPENSATION_NOT_INCLUDED in items) == applies
    if applies:
        b = next(b for b in out['근거'] if b['조항'] == '제1008조')
        assert (b['시행본'], b['원문확인일'], b['확인방법']) == ('2026-03-17', '2026-12-01', RECHECK_METHOD)


def test_e_date_neutral_schema_guidance():
    out = server.inheritance_intake()['결과']['스키마']
    desc = out['$defs']['Heirs']['properties']['세대생략_상속액']['description']
    assert '종전 사망·결격 / 현행' in desc
    assert '상속권 상실은 적용 시기를 부칙으로 확인' in desc
    historical = server.inheritance_intake({'상속개시일': '2024-04-24'})
    basis = next(b for b in historical['근거'] if b['조항'] == '제1001조')
    assert basis['시행본'] == '2026-03-17'


def test_f_codex_override_is_per_tool_and_keeps_sandbox(tmp_path, monkeypatch):
    from scripts import verify_clients
    config = tmp_path / 'mcp.json'
    config.write_text(json.dumps({'mcpServers': {'tax-brain': {'command': 'uv', 'args': ['run', 'tax-brain-mcp']}}}))
    monkeypatch.setattr(verify_clients.shutil, 'which', lambda name: name)
    command = verify_clients.client_command('codex', config, 'inheritance_review', '지시', tmp_path / 'final')
    overrides = [command[i+1] for i, v in enumerate(command) if v == '-c']
    assert [s for s in overrides if 'approval' in s] == ['mcp_servers.tax-brain.tools.inheritance_review.approval_mode="approve"']
    assert command[command.index('--sandbox')+1] == 'read-only'
    assert '--strict-config' in command
    assert not any('dangerously' in s for s in command)
