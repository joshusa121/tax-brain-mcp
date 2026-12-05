"""조회 기록(scripts/_gift_law_records.py)에서 감사 기록과 gift/sources.json을 만든다. 계산 없음."""
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from _gift_law_records import RECORDS, UNVERIFIED  # noqa: E402

CHECKED = '2026-12-05'
NTS_RULES = 'https://taxlaw.nts.go.kr/st/USESTD002M.do?ntstBscId=100000000000001561'


def iso(v):
    return f'{v[:4]}-{v[4:6]}-{v[6:]}' if len(v) == 8 and v.isdigit() else None


def build():
    audit = ROOT / 'docs/verify/v0.4-law-articles.json'
    audit.write_text(json.dumps({'확인일': CHECKED, '확인방법': 'korean-tax law_article/basic_rules를 이 세션에서 직접 호출(본문 전문이 아니라 범위·요지 기록)',
                                 '기록': RECORDS, '미확인': UNVERIFIED}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    entries = {}
    for rec in RECORDS:
        law, art = rec['법령'], rec['조항']
        if rec['종류'] == '통칙':
            key = f"{law}|통칙 {rec['범위']}|2024"
            entries[key] = {'종류': '통칙', '법령': law, '조항': '기본통칙 ' + rec['범위'], '시행본': None, '원문확인일': CHECKED,
                            '확인방법': 'korean-tax basic_rules(2024년 고시본) 직접 조회; 실행 중 재조회 없음',
                            '출처': '국세청 국세법령정보시스템', '링크': NTS_RULES,
                            '인용문': f"{law} 기본통칙 {rec['범위']} (2024년 고시본): {rec['요지']}"}
            continue
        key = f"{law}|{art}|{rec['as_of']}"
        base = 'https://www.law.go.kr/법령/' + quote(law.replace(' ', ''), safe='') + '/' + art
        entries[key] = {'종류': '조문', '법령': law, '조항': art, '시행본': iso(rec['적용시행일']), '원문확인일': CHECKED,
                        '확인방법': f"korean-tax law_article(as_of={rec['as_of']}) 직접 조회; 실행 중 재조회 없음",
                        '출처': '법제처 국가법령정보센터', '링크': base,
                        '인용문': f"{law} {art} ({rec['범위']}) · {rec['적용시행일']} 시행본 · {CHECKED} 원문 확인: {rec['요지']}"}
    entries['상속세 및 증여세법|집행기준 47-0-1·2, 47-36-1~6|2026'] = {
        '종류': '집행기준', '법령': '상속세 및 증여세법', '조항': '집행기준 47-0-1·2, 47-36-1~6', '시행본': None, '원문확인일': None,
        '확인방법': '설계 문서의 항목명·쪽(137~139쪽) 기록만 있음; PDF 본문 미확인', '출처': '국세청 상속세 및 증여세법 집행기준',
        '링크': None, '인용문': '상속세 및 증여세법 집행기준 47-0-1·2, 47-36-1~6 · 항목명·쪽만 확인, 본문 미확인'}
    raw = audit.read_bytes()
    out = {'확인일': CHECKED, '조회기록SHA256': hashlib.sha256(raw).hexdigest(), '근거': entries, '미확인': UNVERIFIED}
    (ROOT / 'tax_brain_mcp/gift/sources.json').write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return len(entries)


if __name__ == '__main__':
    print(build())
