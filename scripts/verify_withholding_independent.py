"""Independent audit from Openhago requirements R1/R2; no vendor oracle imports.

Run: uv run python scripts/verify_withholding_independent.py
Only the system under test imports vendor. Expected values use source CSV bytes
from the recorded git commit, and formulas transcribed from requirements prose.
The original repository is read-only; no imports or bytecode writes occur there.
"""
from __future__ import annotations

import asyncio
import csv
from fractions import Fraction as Q
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.redact_evidence import Redactor
from tax_brain_mcp.server import payroll_withholding_tax

OUT = ROOT / 'docs/verify/v0.2-independent'
UPSTREAM_COMMIT = '93422c8333ec1c66cf0b4d28f21b4c13253e2006'
COMMON = Path(subprocess.check_output(['git', 'rev-parse', '--git-common-dir'], cwd=ROOT, text=True).strip()).resolve()
SOURCE = Path(os.environ['OPENHAGO_REPO']) if os.environ.get('OPENHAGO_REPO') else COMMON.parent.parent / 'Openhago'
REDACTOR = Redactor(original_repo=SOURCE)
VENDOR = ROOT / 'tax_brain_mcp/vendor/openhago_withholding'


def source_blob(path):
    return subprocess.check_output(['git', '-C', str(SOURCE), 'show', f'{UPSTREAM_COMMIT}:{path}'])


def save(name, data):
    REDACTOR.dump(OUT / name, data)


def integrity():
    records = []
    for original, target in [('openhago/withholding.py', 'withholding.py'),
                             *[(f'data/withholding/{p}', p) for p in ('table.csv', 'versions.csv', 'formulas.csv', 'SOURCE.md')],
                             ('LICENSE', 'LICENSE')]:
        a, b = source_blob(original), (VENDOR / target).read_bytes()
        records.append({'source': original, 'target': target, 'byte_identical': a == b,
                        'source_sha256': hashlib.sha256(a).hexdigest(), 'vendor_sha256': hashlib.sha256(b).hexdigest()})
    save('preservation.json', {'source_commit': UPSTREAM_COMMIT, 'files': records})
    assert all(r['byte_identical'] for r in records)
    assert records[1]['source_sha256'] == '03aeac33ba73f0451ca6df036a47de027d81923d7b5175835d503c4809bc2b26'
    rows = list(csv.DictReader(io.StringIO(source_blob('data/withholding/table.csv').decode('utf-8'))))
    # Literal T10 list in requirements R1, independently checked against both base rows.
    t10 = [1507400, 1431570, 1200840, 1170840, 1140840, 1110840, 1080840, 1050840, 1020840, 990840, 960840]
    for row in rows:
        if int(row['구간 하한']) == 10_000_000:
            assert [int(row[f'가족 {n}명']) for n in range(1, 12)] == t10
    return rows


def expected(wage, family, children, ratio, version, row):
    """R1(3-6), high-wage table, R2. No formulas.csv or vendor function."""
    n = min(family, 11)
    base = Q(int(row[f'가족 {n}명']))
    if family > 11:
        base -= (int(row['가족 10명']) - int(row['가족 11명'])) * (family - 11)
    if wage > 10_000_000:
        for upper, lower, offset, slope in [
            (14_000_000, 10_000_000, 25_000, Q(98,100)*Q(35,100)),
            (28_000_000, 14_000_000, 1_397_000, Q(98,100)*Q(38,100)),
            (30_000_000, 28_000_000, 6_610_600, Q(98,100)*Q(40,100)),
            (45_000_000, 30_000_000, 7_394_600, Q(40,100)),
            (87_000_000, 45_000_000, 13_394_600, Q(42,100)),
            (None, 87_000_000, 31_034_600, Q(45,100)),
        ]:
            if upper is None or wage <= upper:
                base += offset + (wage - lower) * slope
                break
    one, two, extra = (12500, 29160, 25000) if version == '2026-01' else (20830, 45830, 33330)
    credit = 0 if children == 0 else one if children == 1 else two + (children - 2) * extra
    after = max(Q(0), base - credit)
    scaled = after * Q(ratio, 100)
    truncated = int(scaled // 10) * 10
    income = 0 if truncated < 1000 else truncated
    local = income // 100 * 10
    return {'表': base, '차감액': credit, '차감후': after, '비율후': scaled, '절사': truncated,
            '부징수': truncated < 1000, '소득세': income, '지방소득세': local, '합계': income + local,
            '지방절사전': Q(income, 10)}


def observed(envelope):
    result = envelope['결과']
    if '오류' in result:
        return result
    stages = result['단계별 값']
    def exact(key):
        rem = stages['원 미만 잔액'].get(key, {'분자': 0, '분모': 1})
        return Q(stages[key]) + Q(rem['분자'], rem['분모'])
    return {'表': exact('표 세액'), '차감액': stages['자녀 차감액'], '차감후': exact('자녀 차감 후'),
            '비율후': exact('비율 적용 후'), '절사': stages['10원 미만 버림'],
            '부징수': stages['소액 부징수 적용 여부'], '소득세': result['소득세'],
            '지방소득세': result['지방소득세'], '합계': result['합계'], '지방절사전': exact('지방소득세 절사 전')}


def exhaustive(rows):
    count = {'table': 0, 'high_wage': 0, 'large_family': 0}
    mismatches, missing = [], []
    digest = hashlib.sha256()
    def compare(w, n, c, r, row, group):
        version = row['판 번호']
        payroll = {'월급여액': w, '공제대상가족수': n, '자녀수': c, '징수비율': r,
                   '지급연월': '2026-02' if version == '2026-01' else '2026-03'}
        want = expected(w, n, c, r, version, row)
        envelope = payroll_withholding_tax(payroll)
        got = observed(envelope)
        count[group] += 1
        if want != got:
            mismatches.append({'group': group, 'input': payroll, 'expected': want, 'actual': got})
        if not envelope.get('근거') or not all(envelope.get('기준일', {}).values()):
            missing.append(payroll)
        digest.update(json.dumps([payroll, want, got], sort_keys=True, ensure_ascii=False, default=str).encode('utf-8') + b'\n')
    for idx, row in enumerate(rows):
        low, high = int(row['구간 하한']), int(row['구간 상한'])
        for w in (low, high - 1, (low + high - 1) // 2):
            for n in range(1, 12):
                for c in range(min(3, n - 1) + 1):
                    for r in (80, 100, 120):
                        compare(w, n, c, r, row, 'table')
        if (idx + 1) % 200 == 0:
            print(f'table rows {idx + 1}/{len(rows)}; comparisons {count["table"]}', flush=True)
    for version in ('2026-01', '2026-03'):
        base = next(x for x in rows if x['판 번호'] == version and int(x['구간 하한']) == 10_000_000)
        wages = sorted({10_000_000, 10_000_001, 100_000_000, *[b+d for b in (14_000_000, 28_000_000, 30_000_000, 45_000_000, 87_000_000) for d in (-1, 0, 1)]})
        for w in wages:
            for n in (1, 4, 11, 12, 16, 50):
                for c in (0, min(3, n-1)):
                    for r in (80, 100, 120):
                        compare(w, n, c, r, base, 'high_wage')
        for w in (770000, 3000000, 3500000, 3700000, 9999999, 10000000):
            row = next(x for x in rows if x['판 번호'] == version and int(x['구간 하한']) <= w < int(x['구간 상한']))
            for n in (12, 16, 50):
                for c in (0, 3):
                    for r in (80, 100, 120):
                        compare(w, n, c, r, row, 'large_family')
    summary = {'counts': count, 'total': sum(count.values()), 'mismatch_count': len(mismatches),
               'missing_evidence_or_dates': len(missing), 'ordered_comparison_sha256': digest.hexdigest(),
               'table_rows_per_version': {v: sum(x['판 번호'] == v for x in rows) for v in ('2026-01', '2026-03')},
               'note': 'Three samples retained even when identical on the one-won 10M base row. Additional high-wage cases retain duplicate child=0 for family=1.'}
    save('recalculation.json', summary)
    save('mismatches.json', mismatches)
    save('missing-envelope-fields.json', missing)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    assert not mismatches and not missing, 'Independent comparison failed; see saved evidence'


async def boundaries():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    base = {'월급여액': 3519000, '공제대상가족수': 4, '자녀수': 2, '징수비율': 120, '지급연월': '2026-03'}
    patches = [('month-'+m, {'지급연월': m}) for m in ('2026-02', '2026-03', '2025-12', '2027-01')]
    patches += [('wage-'+str(w), {'월급여액': w}) for w in (769999, 770000, 9999999, 10000000, 10000001)]
    patches += [('family-0', {'공제대상가족수': 0}), ('family-12', {'공제대상가족수': 12}),
                ('children-equal', {'자녀수': 4}), ('children-greater', {'자녀수': 5}),
                ('ratio-90', {'징수비율': 90}), ('unknown-field', {'없는칸': 0}),
                ('month-short', {'지급연월': '2026-2'}), ('month-invalid', {'지급연월': '2026-13'}),
                ('month-day', {'지급연월': '2026-03-01'})]
    records = []
    params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'], cwd=str(ROOT), env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as errors:
        async with stdio_client(params, errlog=errors) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for label, patch in patches:
                    arguments = {'payroll': {**base, **patch}}
                    reply = (await session.call_tool('payroll_withholding_tax', arguments)).model_dump(mode='json')
                    env = reply.get('structuredContent')
                    if not reply.get('isError') and env is None:
                        env = json.loads(reply['content'][0]['text'])
                    kind = 'isError' if reply.get('isError') else '봉투+결과.오류' if env['결과'].get('오류') else '정상'
                    records.append({'label': label, 'arguments': arguments, 'classification': kind, 'response': reply})
        errors.seek(0)
        REDACTOR.write_text(OUT / 'mcp-stderr.txt', errors.read())
    save('mcp-boundaries.json', records)
    return records


def evidence(records):
    doc_path = 'docs/01-급여-원천세-요구사항.md'
    doc = (SOURCE / doc_path).read_text(encoding='utf-8')
    committed = source_blob(doc_path)
    versions = list(csv.DictReader(io.StringIO(source_blob('data/withholding/versions.csv').decode('utf-8'))))
    mapping = [('소득세법', '제86조', 'S05', None), ('지방세법', '제103조의13', 'S06', '2026-01-01'),
               ('국고금 관리법', '제47조', 'S07', None), ('지방세기본법', '제59조', 'S08', None)]
    checked = []
    for record in records[:2]:
        env = record['response'].get('structuredContent') or json.loads(record['response']['content'][0]['text'])
        version = next(v for v in versions if v['판 번호'] == env['결과']['단계별 값']['적용한 판 번호'])
        for basis in env['근거']:
            if basis['조항'] == '별표 2':
                expected_basis = [version['법령명'], version['조'], version['개정령 시행일'], version['확인일'], version['출처 URL']]
                provenance = 'versions.csv ' + version['판 번호']
            else:
                law, article, sid, effective = next(x for x in mapping if x[:2] == (basis['법령'], basis['조항']))
                url = re.search(r'\[' + sid + r'\]: (\S+)', doc).group(1)
                expected_basis = [law, article, effective, '2026-12-01', url]
                provenance = 'requirements appendix ' + sid
            actual = [basis[k] for k in ('법령', '조항', '시행본', '원문확인일', '링크')]
            checked.append({'version': version['판 번호'], 'source': provenance, 'expected': expected_basis, 'actual': actual, 'match': actual == expected_basis})
    save('evidence-audit.json', {'requirements_worktree_sha256': hashlib.sha256(doc.encode()).hexdigest(),
                               'requirements_recorded_commit_sha256': hashlib.sha256(committed).hexdigest(),
                               'requirements_byte_identical': (SOURCE / doc_path).read_bytes() == committed, 'checks': checked})
    assert all(x['match'] for x in checked)


def inheritance():
    # Isolated git archive, not a checkout/worktree; never touches main or its files.
    program = """import json,pathlib,re
from tax_brain_mcp import server
out=[]
for p in sorted(pathlib.Path('docs/examples').glob('*.입력.json')):
 intake=json.loads(p.read_text(encoding='utf-8'))
 report=p.with_name(p.name.replace('.입력.json','.보고서.md')).read_text(encoding='utf-8')
 today=re.search(r'판정 기준일: (\\d{4}-\\d{2}-\\d{2})',report).group(1)
 for tool in ('inheritance_intake','inheritance_review','inheritance_deadlines','inheritance_split_plans'):
  args={'intake':intake}
  if tool!='inheritance_intake': args['today']=today
  if tool=='inheritance_review': args['markdown']=False
  out.append({'example':p.name[:2],'tool':tool,'response':getattr(server,tool)(**args)})
print(json.dumps(out,ensure_ascii=False))
"""
    archived = subprocess.check_output(['git', 'archive', '--format=zip', 'origin/main', 'tax_brain_mcp', 'docs/examples'], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix='withholding-main-') as tmp:
        with zipfile.ZipFile(io.BytesIO(archived)) as z:
            z.extractall(tmp)
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        old = json.loads(subprocess.check_output([sys.executable, '-c', program], cwd=tmp, env=env))
        new = json.loads(subprocess.check_output([sys.executable, '-c', program], cwd=ROOT, env=env))
    save('inheritance-main-responses.json', old)
    save('inheritance-branch-responses.json', new)
    comparisons = [{'example': a['example'], 'tool': a['tool'], 'full_envelope_identical': a == b} for a, b in zip(old, new)]
    save('inheritance-comparison.json', {'main_commit': subprocess.check_output(['git', 'rev-parse', 'origin/main'], cwd=ROOT, text=True).strip(), 'comparisons': comparisons})
    diff = subprocess.check_output(['git', 'diff', '--unified=0', 'origin/main..HEAD', '--', 'tests/', 'tax_brain_mcp/inheritance', 'tax_brain_mcp/vendor/upstage_calc'], cwd=ROOT).decode('utf-8')
    REDACTOR.write_text(OUT / 'inheritance-and-tests.diff.txt', diff)
    print(f'inheritance: {len(comparisons)} cases; equal {sum(x["full_envelope_identical"] for x in comparisons)}', flush=True)
    assert len(comparisons) == 16 and all(x['full_envelope_identical'] for x in comparisons)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    OUT.mkdir(exist_ok=True)
    try:
        rows = integrity()
        records = asyncio.run(boundaries())
        evidence(records)
        inheritance()
        exhaustive(rows)
    except Exception:
        import traceback
        print(REDACTOR.text(traceback.format_exc()), file=sys.stderr)
        raise SystemExit(1)
