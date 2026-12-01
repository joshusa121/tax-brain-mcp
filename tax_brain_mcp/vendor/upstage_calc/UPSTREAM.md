# 상류 출처와 변경 내역

- 원 저장소: https://github.com/UpstageAI/korean-tax-calc-mcp
- 기준 커밋: `d96bf24` (GitHub contents API의 `ref=d96bf24`로 직접 읽어 대조).
- 라이선스: [MIT © 2026 Upstage](LICENSE). 원본 포크의 `inheritance_agent/LICENSE.upstream`을 그대로 복사했다.
- 직접 가져온 위치: 비공개 원본 포크의 `inheritance_agent/`. 이 디렉터리의 계산 코드와 데이터는 그 포크본과 바이트 단위로 같다. 상류 최신 버전으로 교체하거나 새 계산 기능을 넣지 않았다.

| 이 경로 | d96bf24의 원본 경로 | 포크에서의 변화 |
|---|---|---|
| calc.py | korean_tax_calc_mcp/engine/calc_inhgift.py | 아래 계산 변경 목록 |
| vocab.py | korean_tax_calc_mcp/vocab.py | `rule`/`rule_on`에 필요한 로딩·이름 조회만 남긴 축소본 |
| data/rules.json | korean_tax_calc_mcp/data/facts_vocab.json | 104개 항목 중 상속·증여 11개 발췌; 각 항목 객체는 상류와 동일 |
| exact.py | korean_tax_calc_mcp/engine/exact.py | 내용 동일(체크아웃 줄바꿈 제외) |

`exact.py` 판정: d96bf24의 `korean_tax_calc_mcp/engine/exact.py`와 UTF-8 텍스트를 줄바꿈 정규화 후 대조해 차이 0줄을 확인했으므로 상류 유래로 판정하고 vendor에 둔다.

## calc.py: d96bf24 대비 포크의 diff 요약

- 출처 주석 추가, `vocab` 상대 import 위치 변경, `round_won` import 추가.
- 인적공제의 자녀·미성년·연로·장애인별 내역과 개별 합계 반환 추가. 일괄공제 선택값과 개별 인적공제 표시값 분리.
- 배우자공제 한도 계산의 자산총액에 추정상속재산을 포함.
- 추정상속재산을 채무 전체 또는 처분·인출 재산 종류별로 묶고, 1년/2년 합계를 비교하는 처리와 미입력 안내 추가.
- 원 단위 비례 배분, 동일 구분 상속인의 표시명, 상속인별 과세표준 상당액·산출세액·공제·납부액 안분 추가. 취득액 불일치 또는 미입력 시 안분 보류.
- 세대생략 상속·유증 목록, 미성년 판정액, 수유자 사전증여 귀속과 미확인 시 할증 범위 처리 추가.
- 증여세액공제의 과세가액 기준·증여 과세표준·상속인/수유자별 한도와 입력 미확인 안내 추가.
- 신고 여부와 기한 내 신고 여부를 분리하고, 기한 후 신고에서는 신고세액공제를 적용하지 않도록 처리.
- 근거 인용의 제18조·제26조 항 표기 수정 및 제27조·제28조·제3조의2·시행령 관련 인용 추가.
- 결과·계산·판단에 위 단계의 금액·범위·개인별 내역·확인필요 필드 추가. `gift_tax` 계산 함수는 변경 없음.

## vocab.py / rules.json

- 원본 vocab의 별칭·분류 검색, 연도 범위 전체 조회와 근거 조회 등은 제외하고 규칙 조회에 필요한 부분만 유지했다.
- 포크는 `data/rules.json`을 읽고 캐시하며, 이름으로 한 항목을 찾은 뒤 기본 판단에 해당 적용기간의 판단을 덮어쓴다. 없는 항목은 `KeyError`다.
- `rules.json`에는 상속세 인적공제, 배우자·금융·동거주택공제, 장례비용, 감정평가수수료, 추정상속재산, 과세최저한, 증여재산공제, 혼인출산 증여재산공제, 신고세액공제율을 남겼다. 설명 메타데이터가 바뀌고 상류의 축·확인 등 최상위 필드는 제외됐다. 세법 숫자는 추가 수정하지 않았다.

## 이 저장소에서의 경계

운영 코드에서는 vendor의 공개 `inheritance_tax`만 호출한다. 원본 rules의 비공개 `_금융재산공제` 호출 1곳은 동일한 순금융재산을 공개 `inheritance_tax`에 넘겨 `계산.금융재산상속공제`를 읽도록 바꿨다. 상속인·보험금 시나리오의 다른 입력이 이 공제 표시값에 섞이지 않도록 원본과 같은 별도 공제 조회를 유지했다. 포크에서 가져온 회귀 테스트는 원본 검증 대상을 보존하기 위해 vendor 비공개 함수도 직접 검사한다.

`calc.py` 머리의 `LICENSE.upstream` 표기는 포크 당시 주석이다. 이 배포물의 해당 라이선스 파일명은 `LICENSE`다. 외부 서류 읽기·AI 호출·상류 MCP 서버는 가져오지 않았다.

## vendor 밖의 상류 테스트와 포크 이식 목록

`tests/vendor/test_calc_upstream_cases.py`의 상류 원래 경로는
[`tests/test_inheritance_tax.py`](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/d96bf24/tests/test_inheritance_tax.py)다.
이 파일에도 [MIT © 2026 Upstage](LICENSE)가 적용된다. import 경로를 이 패키지에 맞췄으며 상류 사례는 국세청 공식 사례가 아니다.

아래 목록은 비공개 원본 프로젝트의 포크에서 옮긴 파일을 모은 것이다. 포크의 추가 구현까지 모두 Upstage 저작물이라는 뜻은 아니다.
상류 유래 부분의 MIT 고지는 위 라이선스로, 포크 및 이 저장소의 기여분은 루트 [MIT](../../../LICENSE)로 구분한다.
실제 권리 귀속과 `작업실` 명의의 적정성은 소유자가 확인할 사항이다.

| 원본 포크 경로 | 이 저장소 경로 | 이식·변경 범위 |
|---|---|---|
| `inheritance_agent/followups.py`, `holidays.py` | `tax_brain_mcp/inheritance/`의 같은 파일명 | 최초 이식 당시 텍스트 동일 |
| `inheritance_agent/plans.py`, `report.py`, `rules.py`, `scenarios.py`, `schedule.py`, `schema.py` | `tax_brain_mcp/inheritance/`의 같은 파일명 | import 조정, 입력·분할 명세 검증, 근거·날짜·안내 변경. 계산 엔진과 세법 숫자는 유지 |
| `docs/examples/`의 사례 01~04 입력 JSON·보고서 Markdown (8파일) | `docs/examples/`의 같은 파일명 | 합성 사례 텍스트 동일 |
| `tests/test_calc_verified.py`, `test_rules_report.py`, `test_stage2.py`, `test_review3.py`, `test_review4.py`, `test_presumed_bundles.py`, `test_feedback_20261105.py` | `tests/`의 같은 파일명 | import 조정 및 개인 이름 대신 역할 표기 |
| `tests/test_followups.py` | `tests/test_followups.py` | followups·schema·report 검사 이식, HTTP 래퍼 검사 제외 |
| `tests/test_dispute.py` | `tests/test_dispute.py` | plans·schedule 검사 4개 이식, 협의서 검사 제외. 제1115조① 근거 기대 1건 추가 |
| `tests/test_calc_upstream_cases.py` | `tests/vendor/test_calc_upstream_cases.py` | 위 상류 테스트의 포크 사본, import 조정 |

합계: 포크 대응 모듈 8개, 예제 8개, 테스트 10개(상류 유래 1개 포함).
이식 제외 범위, 금액 대조와 후속 변경은 구현 검증 기록(원시 기록은 비공개 개발 저장소에 보관)에 있다.
