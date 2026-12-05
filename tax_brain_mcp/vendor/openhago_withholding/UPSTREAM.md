# Openhago 간이세액표 원본

## v0.3 보험 모듈 추가

- 가져온 날짜: 2026-12-03. 원본 저장소 HEAD `fd2fe0b80113640c057bbc78e7a7525a96dcf21d`, 작업 트리 깨끗함.
- `openhago/insurance.py` → `insurance.py`: SHA-256 `a237e062e6bb53baec1bd9b78c17bfb99a8a4ea5c3f01f090cea3ce08c34839b`.
- 원본 `withholding.py`와 `LICENSE`는 아래 기존 파일과 바이트·해시가 같아 그대로 공유한다. 보험 모듈의 내부 import가 `.withholding.CalculationError`라 같은 패키지에 두었다.
- 보험료 산식·상수·Fraction 결과는 바이트 보존한다. 외부 `insurance/` 어댑터가 2026 범위와 입력·근거·미확인 정책만 담당한다.
- 원본 `pension.limit_effective` 상반기 값 `2026-01-01`은 그대로 보존하고, 별도 `한도적용기간`에 고시의 실제 시작 `2025-07`을 표시한다. 고용 `effective=2025-12-23`은 조회 시행령 판 날짜이며 요율 최초 적용일로 주장하지 않는다.
- 준비 조사 당시 커밋 `a6ff15bb7d9ac8e6d56bb7ddbea49e1d5275d70b` 이후 HEAD지만 보험 모듈 해시는 조사 기록과 동일하다. 원본 저장소에는 쓰지 않았다.
- MIT의 권한 범위는 원본 코드에 한한다. 공단 계산기 코드·화면·PDF는 가져오지 않았다. 공식 사례 관찰과 미확인 차이는 독립 작성한 테스트로 기록한다.

## v0.2 간이세액표 이식

- 원본 프로젝트: Openhago, MIT © 2026 OpenHago contributors.
- 가져온 커밋: `93422c8333ec1c66cf0b4d28f21b4c13253e2006` (깨끗한 작업 트리).
- 가져온 날짜: 2026-12-02.
- **계산 로직과 데이터는 고치지 않는다.** 아래 파일 모두 원본 바이트 그대로다.
- vendor 수정 diff: 없음. 어댑터가 `WithholdingTable(data_dir)`에 이 디렉터리를 전달한다. 원본 `DEFAULT_DATA` 및 `calculate()`는 수정하지 않았다.
- Git 줄바꿈 변환을 `.gitattributes`에서 끈다. 아래 해시는 원본과 이관본에 동일하다.

| 원본 파일 | 이 디렉터리 파일 | SHA-256 |
|---|---|---|
| openhago/withholding.py | withholding.py | `0ff8aa383d81d8db245a445d6b25ffa594b03885facac5893af2a3d5fc14aa6a` |
| data/withholding/table.csv | table.csv | `03aeac33ba73f0451ca6df036a47de027d81923d7b5175835d503c4809bc2b26` |
| data/withholding/versions.csv | versions.csv | `7ea0ebd515f244db6d98f2fd41d237f59955870c7a0a779dd3ff72187143099d` |
| data/withholding/formulas.csv | formulas.csv | `8db2ad2127b89047a3c3fede544fa36f643f0e354f996a340d3e2ba629cb85cd` |
| data/withholding/SOURCE.md | SOURCE.md | `4ea75a67a15521b879a8acb14a0650fcd37baa482d911985824789c9ba45023b` |
| LICENSE | LICENSE | `cce0820678dd8dcea9410d7d701f1666d6282636de20641fa92d76ca4371a1c1` |

PDF・sources/・audit.json・AUDIT.md는 가져오지 않았다. 전 칸 대조 기록은 원본 프로젝트에 있다. SOURCE.md의 상대 라이선스 링크는 원본 그대로 보존하고 패키지의 LICENSE 안내 파일에서 구성요소별 라이선스를 안내한다. 이 코드·데이터의 라이선스는 바로 옆 [LICENSE](LICENSE)가 권위 있는 사본이다.

근거는 원본 docs/01-급여-원천세-요구사항.md R1·R2·부록(S05~S08)와 versions.csv에서 옮겼다. S05 소득세법 제86조, S07 국고금 관리법 제47조, S08 지방세기본법 제59조는 확인일 2026-12-01이나 개별 시행일은 미기재다. S06 지방세법 제103조의13만 시행본 2026-01-01이 명시된다. 실행 중 온라인 재확인은 하지 않는다.

원본 docs/04-간이세액표-독립-검증.md를 읽었다. 원본은 2026년만 지원하고 770,000원 미만은 계산을 중단한다. 2025년이나 2027년 이후 규칙을 추정하지 않는다. 1~2월 판의 대통령령 36000은 확보한 법령 시행본 식별자이며 별표 자체 개정일을 뜻하지 않는다. 3월 판의 개정령 시행일은 2월 27일, 원천징수 적용일은 3월 1일이다.

테스트 기대값은 docs/01 9.2·9.3에서 옮겼다. 원본 tests/test_withholding.py 및 tests/test_withholding_independent.py를 참조해 경계 입력과 분수 표시 검증을 보완했다. 보험·비과세 분류 네 사례는 이번 도구 범위 밖으로 명시적으로 skip한다.
