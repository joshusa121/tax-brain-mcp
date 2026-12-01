"""과거 진단 재현용이며 포함된 tests/fixtures 저장본과 당시 제품 동작이 필요하다; 현재 코드와 전체 응답이 다르면 중단한다.

예제 04 입력 재구성 진단. 실행 코드 변경 없이 가정별 차이를 기록한다.

uv run python scripts/diagnose_split_plans.py
가정별 결과는 법적 정답이 아니며 선택지를 채택하거나 서버 동작을 변경하지 않는다.
"""
import json
from pathlib import Path
from datetime import date
from fractions import Fraction
import hashlib
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.redact_evidence import Redactor
REDACTOR = Redactor()

from tax_brain_mcp.server import inheritance_split_plans
from tax_brain_mcp.inheritance.schema import Intake
from tax_brain_mcp.inheritance.report import build_report
from tax_brain_mcp.inheritance.plans import split_plans, default_plans, heirs_of, _amounts, _split

OUT = ROOT / 'docs/verify/split-plans-diagnosis'
OUT.mkdir(exist_ok=True)
day = date(2025, 11, 4)
examples = sorted((ROOT / 'docs/examples').glob('*.입력.json'))
def write(name, value):
    REDACTOR.dump(OUT / name, value)

checks = []
for p in examples[:3]:
    payload = json.loads(p.read_text(encoding='utf-8'))
    actual = inheritance_split_plans(payload, today=day.isoformat())
    before_path = ROOT / 'tests/fixtures/split-plans-diagnosis' / f'{p.name[:2]}-before.json'
    before = json.loads(before_path.read_text(encoding='utf-8'))
    def digest(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
    checks.append({'예제': p.name[:2], '전체_JSON_동일': actual == before,
                   '기대_SHA256': digest(before), '실제_SHA256': digest(actual)})
    assert actual == before, f'{p.name[:2]} 결과가 진단 시작 전과 다름'
write('01-03-comparison.json', checks)

payload = json.loads(examples[3].read_text(encoding='utf-8'))
obj = Intake.model_validate(payload)
try:
    split_plans(obj, today=day)
except Exception as exc:
    REDACTOR.write_text(OUT / '04-exception.txt', traceback.format_exc())
    write('04-validation-errors.json', exc.errors(include_url=False, include_context=False))

rep = build_report(obj, today=day)
alloc_base = rep['세액']['과세가액'] - sum([obj.사전증여.배우자에게_10년, obj.사전증여.상속인에게_10년, obj.사전증여.그외에게_5년])
heirs = heirs_of(obj)
legal_rows = [x.model_dump(mode='json') for x in obj.상속인별 if x.구분 != '수유자']
legatees = [x.model_dump(mode='json') for x in obj.상속인별 if x.구분 == '수유자']
legatee_amount = sum(x['상속재산_취득액'] for x in legatees)
out = []
for plan in default_plans(obj, rep):
    amounts = _amounts(obj, heirs, plan)
    for mode in ['identity_only', 'fixed_legatee', 'all_beneficiaries', 'preserve_input']:
        if mode == 'preserve_input' and plan['이름'] != '지금 입력한 몫':
            continue
        data = obj.model_dump(mode='json')
        data['배우자_실제상속액'] = amounts[0]
        if mode != 'preserve_input':
            if mode == 'identity_only':
                allocations = _split(alloc_base, [Fraction(a) for a in amounts])
                all_rows = [dict(x, 상속재산_취득액=a) for x, a in zip(legal_rows, allocations)] + legatees
            elif mode == 'fixed_legatee':
                allocations = _split(alloc_base - legatee_amount, [Fraction(a) for a in amounts])
                all_rows = [dict(x, 상속재산_취득액=a) for x, a in zip(legal_rows, allocations)] + legatees
            else:
                allocations = _split(alloc_base, [Fraction(a) for a in amounts] + [Fraction(x['상속재산_취득액']) for x in legatees])
                all_rows = [dict(x, 상속재산_취득액=a) for x, a in zip(legal_rows + legatees, allocations)]
            data['상속인별'] = all_rows
        candidate = Intake.model_validate(data)
        result = build_report(candidate, today=day)
        per = result['계산내역']['상속인별']
        second = build_report(Intake(상속개시일=obj.상속개시일, 거주자=True, 상속인={'배우자':False,'자녀수':obj.상속인.자녀수}, 기타재산=amounts[0], 기한내신고_예정=True), today=day)['세액']['납부할세액']
        out.append({'분할안':plan['이름'], '가정':mode, '배우자_실제상속액':amounts[0], '입력':data['상속인별'], '이번_납부할세액':result['세액']['납부할세액'], '상속인별':per['상속인'], '안분_보류':per.get('안분_보류'), '취득액합계':per['취득액합계'], '취득액합계_기준':per['취득액합계_기준'], '이차_납부할세액':second, '이차_대조':'대조 기준 없음'})
write('04-options.json', out)
for row in out:
    print(row['분할안'], row['가정'], row['이번_납부할세액'], [x['납부할세액'] for x in row['상속인별']], row['취득액합계'], row['이차_납부할세액'])
