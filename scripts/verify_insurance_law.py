"""Read-only monthly law_article(as_of) audit through the installed korean-tax.

No customer facts, credentials or local configuration are saved in evidence.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LEVY = '고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률'
PROVISIONS = {
    '국민연금법': ['제88조', '제117조'],
    '국민연금법 시행령': ['제5조'],
    '국민건강보험법': ['제69조', '제73조', '제76조', '제107조'],
    '국민건강보험법 시행령': ['제32조', '제44조'],
    '노인장기요양보험법': ['제9조', '제11조', '제64조'],
    '노인장기요양보험법 시행령': ['제4조'],
    LEVY: ['제13조', '제16조', '제16조의3'],
    LEVY + ' 시행령': ['제12조', '제19조'],
    '국고금 관리법': ['제47조'],
}


def inner():
    from korean_tax_mcp.server import law_article, article_addenda
    dates = [f'2026{m:02}01' for m in range(1, 13)] + ['20261127', '20270101']
    queries = [(law, article, d) for law, articles in PROVISIONS.items()
               for article in articles for d in dates]
    queries += [(law, '전체', d) for law in (
        '국민연금 기준소득월액 하한액과 상한액', '월별 건강보험료액의 상한과 하한에 관한 고시')
        for d in ('20260101', '20260701', '20270101')]
    queries += [('월별 건강보험료액의 상한과 하한에 관한 고시', article, '20260101')
                for article in ('제2조', '제3조')]
    def fetch(q):
        law, article, d = q
        try:
            response = law_article(law_name=law, article=article, as_of=d)
        except Exception:
            response = {'오류': '조회 실패: 미확인'}
        return {'법령': law, '조항': article, 'as_of': d, '응답': response}
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(fetch, queries))
    path = ROOT / 'docs/verify/v0.3-law-articles.json'
    addenda = [article_addenda(law_name=law, promulgated=d) for law, d in
               [('국민연금법', '20250402'), ('노인장기요양보험법', '20260526')]]
    path.write_text(json.dumps({'확인일': '2026-12-03', '기록': records, '부칙': addenda}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'law_article audit: {len(records)} queries recorded', flush=True)


if __name__ == '__main__':
    if '--inner' in sys.argv:
        inner()
    else:
        config = json.loads(Path(os.environ.get('LAW_MCP_CONFIG', str(Path.home() / '.claude.json'))).read_text(encoding='utf-8'))
        settings = config['mcpServers']['korean-tax']
        result = subprocess.run([settings['command'], str(Path(__file__).resolve()), '--inner'],
                                env={**os.environ, **settings.get('env', {}), 'PYTHONIOENCODING': 'utf-8'},
                                capture_output=True)
        print(result.stdout.decode('utf-8', errors='replace'))
        if result.returncode:
            print('Installed korean-tax audit failed; details withheld to protect local configuration.')
        raise SystemExit(result.returncode)
