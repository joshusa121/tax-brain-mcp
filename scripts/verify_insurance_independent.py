"""문서 산식만으로 작성한 독립 정수 oracle. 원본 함수를 기대값에 쓰지 않는다.

모든 지원월, 연금 천원 구간, 건강 10원 결과 구간의 경계 양옆을 대조한다.
고용은 상한 없는 산식이므로 0~1만원의 모든 원 나머지와 큰 금액을 검사한다.
전 정수 무한대 전수 검증이라는 뜻이 아니다. 판정은 1원 차이도 허용하지 않는다.
"""
from datetime import date
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def oracle(base, month):
    # Research report §3.2: integer arithmetic with rational numerators/denominators.
    lo, hi = (400000,6370000) if month < 7 else (410000,6590000)
    pension_base = min(hi,max(lo,base//1000*1000))
    pension = pension_base*475//100000*10
    health_numerator = min(9183480*10000,max(20160*10000,base*719))
    health = health_numerator//200000*10
    care = health*9448//719000*10 if month < 11 else health*1314//100000*10
    employment = base*9//10000*10
    return pension,health,care,employment


def run():
    from tax_brain_mcp.vendor.openhago_withholding import insurance as engine
    comparisons = 0
    failed = []
    def check(label, expected, actual, base, month):
        nonlocal comparisons
        comparisons += 1
        if expected != actual and len(failed) < 20:
            failed.append({'보험':label,'기준액':base,'월':month,'기대':expected,'실제':actual})

    # Every pension thousand bucket, both adjacent won, in every supported month.
    pension_bases = {0,10**12}
    for b in range(0,6591001,1000):
        pension_bases.update((max(0,b-1),b,b+1))
    rng = random.Random(20261203)
    ordinary = [rng.randrange(0,200000000) for _ in range(2000)]
    for m in range(1,13):
        month = f'2026-{m:02}'
        for base in pension_bases:
            check('국민연금',oracle(base,m)[0],engine.pension(base,month)['after'],base,m)
        for base in ordinary:
            p,h,c,e = oracle(base,m)
            actual_h = engine.health(base)['after']
            for label, expected, actual in [('건강보험',h,actual_h),('장기요양',c,engine.care(actual_h,month)['after']),
                                             ('고용보험',e,engine.employment(base)['after'])]:
                check(label,expected,actual,base,m)
    # Every reachable health premium step (10 won), including both sides of clamps.
    for premium in range(10080,4591741,10):
        boundary = (premium*20000+718)//719
        for base in (max(0,boundary-1),boundary,boundary+1):
            h = oracle(base,1)[1]
            actual_h = engine.health(base)['after']
            check('건강보험',h,actual_h,base,1)
        # Care depends only on the already truncated health premium: exhaustive domain.
        for m in (10,11):
            expected = premium*9448//719000*10 if m == 10 else premium*1314//100000*10
            check('장기요양',expected,engine.care(premium,f'2026-{m:02}')['after'],premium,m)
    for base in list(range(10001)) + [10**9+i for i in range(10001)] + [10**12,10**15]:
        check('고용보험',oracle(base,1)[3],engine.employment(base)['after'],base,1)
    report = {'검증일':date.today().isoformat(),'기대값':'문서 §3.2에서 독립 작성한 정수 산식',
              '비교수':comparisons,'불일치':len(failed),'불일치예':failed,
              '범위':'2026 모든 월; 연금 천원 전 구간 ±1원; 건강보험 근로자분 10원 전 구간 경계 ±1원; 요양 건강보험 연동 전 구간 두 비율; 고용 나머지 전수 및 큰 금액',
              '한계':'공식 법적 인증·무한 금액 전수 검증 아님; 고용 끝수와 11월 이후 공식 UI 차이 미확인은 유지'}
    (ROOT/'docs/verify/v0.3-independent.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(run())
