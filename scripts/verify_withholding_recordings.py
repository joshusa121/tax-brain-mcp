"""Independently judge saved real CLI MCP replies and public Hometax snapshots."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.redact_evidence import Redactor
from tax_brain_mcp.server import payroll_withholding_tax

OUT = ROOT / 'docs/verify/v0.2-independent'


def clients():
    # Requirements 9.2, read directly; intentionally not imported from client harness.
    cases = [(3500000, 1, 0, 100, 127220, 12720),
             (3510000, 3, 1, 80, 33300, 3330),
             (3519000, 4, 2, 120, 4210, 420)]
    results = []
    for client in ('claude', 'codex'):
        for i, (w, n, c, ratio, income, local) in enumerate(cases, 1):
            stem = f'{client}-{i:02}-payroll_withholding_tax'
            path = ROOT / 'docs/verify/v0.2-clients' / (stem + '.attempt-1.rpc.jsonl')
            calls = [x for line in path.read_text(encoding='utf-8').splitlines()
                     if (x := json.loads(line))['request']['method'] == 'tools/call']
            assert len(calls) == 1
            request, response = calls[0]['request'], calls[0]['response']['result']
            assert {k: request['params'][k] for k in ('name', 'arguments')} == {'name': 'payroll_withholding_tax', 'arguments': {'payroll': {
                '월급여액': w, '공제대상가족수': n, '자녀수': c, '징수비율': ratio, '지급연월': '2026-11'}}}
            assert not response.get('isError')
            env = response.get('structuredContent') or json.loads(response['content'][0]['text'])
            observed = [env['결과'][k] for k in ('소득세', '지방소득세', '합계')]
            assert observed == [income, local, income + local]
            assert len(env['근거']) >= 1
            assert env['기준일']['사실기준일'] == '2026-11-01'
            assert env['기준일']['법령시행본'] == '2026-02-27'
            assert env['기준일']['원문확인일'] == '2026-12-01'
            assert env['기준일']['응답일'] == '2026-12-02'
            meta = json.loads(path.with_name(stem + '.attempts.json').read_text(encoding='utf-8'))
            assert meta == [{'attempt': 1, 'exit_code': 0, 'timeout': False}]
            results.append({'client': client, 'example': i, 'expected': [income, local, income + local],
                            'actual': observed, 'evidence_count': len(env['근거']), 'dates': env['기준일'], 'pass': True})
    Redactor().dump(OUT / 'client-independent-judgments.json', results)
    print(f'Client recordings: {len(results)} passed')


def external():
    first = (OUT / 'external-hometax-A.txt').read_text(encoding='utf-8')
    rest = (OUT / 'external-hometax-five.txt').read_text(encoding='utf-8')
    chunks = {'A': first}
    for label, body in re.findall(r'CASE ([B-F]) (.*?)(?=CASE [B-F]|\Z)', rest, re.S):
        chunks[label] = body
    inputs = {'A': (3500000, 1, 0), 'B': (3510000, 3, 1), 'C': (3519000, 4, 2),
              'D': (3000000, 1, 0), 'E': (5000000, 3, 1), 'F': (14000001, 4, 2)}
    chosen = dict(zip('ABCDEF', (100, 80, 120, 100, 80, 120)))
    records = []
    for label, (w, n, c) in inputs.items():
        text = chunks[label]
        assert '시행일(2026.03.01)' in text
        for ratio in (80, 100, 120):
            section = text.split(f'- heading "{ratio}% 선택"')[1].split('- heading ')[0]
            actual = [int(x.replace(',', '')) for x in re.findall(r'- text: "([\d,]+) 원"', section)]
            assert len(actual) == 3
            payroll = {'월급여액': w, '공제대상가족수': n, '자녀수': c, '징수비율': ratio, '지급연월': '2026-11'}
            result = payroll_withholding_tax(payroll)['결과']
            tool = [result[k] for k in ('소득세', '지방소득세', '합계')]
            records.append({'case': label, 'input': payroll, 'requested_case': chosen[label] == ratio,
                            'hometax': actual, 'tool': tool, 'difference': [b-a for a,b in zip(actual,tool)],
                            'match': actual == tool})
    Redactor().dump(OUT / 'external-comparison.json', records)
    assert len(records) == 18 and all(x['match'] for x in records)
    print('Public Hometax: 6 inputs, all 3 ratios = 18 matching results; requested 6 passed')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        clients()
        external()
    except Exception:
        import traceback
        print(Redactor().text(traceback.format_exc()), file=sys.stderr)
        raise SystemExit(1)
