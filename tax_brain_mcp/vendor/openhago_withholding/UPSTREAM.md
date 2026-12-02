# Openhago 간이세액표 원본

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

근거는 원본 docs/01-급여-원천세-요구사항.md R1·R2·부록(S05~S08)와 versions.csv에서 옮겼다. S05 소득세법 제86조, S07 국고금관리법 제47조, S08 지방세기본법 제59조는 확인일 2026-12-01이나 개별 시행일은 미기재다. S06 지방세법 제103조의13만 시행본 2026-01-01이 명시된다. 실행 중 온라인 재확인은 하지 않는다.

원본 docs/04-간이세액표-독립-검증.md를 읽었다. 원본은 2026년만 지원하고 770,000원 미만은 계산을 중단한다. 2025년이나 2027년 이후 규칙을 추정하지 않는다. 1~2월 판의 대통령령 36000은 확보한 법령 시행본 식별자이며 별표 자체 개정일을 뜻하지 않는다. 3월 판의 개정령 시행일은 2월 27일, 원천징수 적용일은 3월 1일이다.

테스트 기대값은 docs/01 9.2·9.3에서 옮겼다. 원본 tests/test_withholding.py 및 tests/test_withholding_independent.py를 참조해 경계 입력과 분수 표시 검증을 보완했다. 보험·비과세 분류 네 사례는 이번 도구 범위 밖으로 명시적으로 skip한다.
