"""Build compact provenance from reviewed law_article audit (no arithmetic)."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    audit = ROOT / 'docs/verify/v0.3-law-articles.json'
    data = json.loads(audit.read_text(encoding='utf-8'))
    result = {'확인일': data['확인일'], '조회기록SHA256': hashlib.sha256(audit.read_bytes()).hexdigest(), '월별': {}}
    for month in [f'2026-{m:02}' for m in range(1, 13)] + ['2027-01']:
        rows = []
        for row in data['기록']:
            if row['as_of'] != month.replace('-', '') + '01' or row['조항'] == '전체':
                continue
            r = row['응답']
            if '적용 시행일' not in r or not r.get('본문') or r['본문'].startswith('조문 없음'):
                raise ValueError('조문 미확인: manifest 생성 중단')
            version = r['적용 시행일']
            rows.append({'종류': '조문', '법령': row['법령'], '조항': row['조항'],
                         '시행본': f'{version[:4]}-{version[4:6]}-{version[6:]}',
                         '원문확인일': data['확인일'],
                         '확인방법': f"korean-tax law_article(as_of={row['as_of']}) 직접 조회; 실행 중 재조회 없음",
                         '출처': '법제처 국가법령정보센터', '링크': r['링크'],
                         '인용문': f"{row['법령']} {row['조항']} · as_of={row['as_of']} 기준 시행본 직접 확인(조문 전문 인용 아님)"})
        # November care law applies to the whole insurance month by the addendum.
        if month == '2026-11':
            row = next(r for r in data['기록'] if r['법령'] == '노인장기요양보험법'
                       and r['조항'] == '제9조' and r['as_of'] == '20261127')
            target = next(r for r in rows if r['법령'] == row['법령'] and r['조항'] == row['조항'])
            target.update(시행본='2026-11-27', 확인방법='korean-tax law_article(as_of=20261127) 및 법률 제21690호 부칙 제3조; 11월 보험료부터 적용',
                          인용문='노인장기요양보험법 제9조 · 2026-11-27 시행본 · 부칙에 따라 11월 보험료부터 반올림 비율 적용')
        result['월별'][month] = rows
    (ROOT / 'tax_brain_mcp/insurance/sources.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    build()
