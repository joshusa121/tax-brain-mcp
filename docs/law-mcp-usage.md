# 법제처 공식 MCP(law-mcp) 사용 주의

2026-12-01 기준. 조사 기록은 [research/2026-12-01-open-law-mcp.md](research/2026-12-01-open-law-mcp.md).

법제처 공식 MCP는 주소 `https://www.law.go.kr/lawmcp` 로 가입·인증키 없이 연결된다. 도구 24개는 모두 읽기 전용이다.

## 지킬 것 두 가지

1. **과거 시점의 조문은 이 MCP로 확인하지 않는다.** 지난 사업연도, 과거 상속개시일·증여일·양도일처럼 과거 날짜에 시행되던 조문이 필요하면 korean-tax 의 `law_article(as_of=기준일)` 을 쓴다. 2026-12-01에 `get_law_as_of_date` 로 상속세 및 증여세법 2025-10-01, 법인세법 2023-12-31, 민법 2024-06-01 을 조회했더니 세 건 모두 "기준일에는 이 법령이 아직 시행되지 않았다"고 답했다. 현행 시행본을 최초 시행본으로 취급하고 있다. 고쳐졌는지는 같은 조회로 다시 확인한 뒤에 쓴다.
2. **질의에 고객 이름, 금액, 사실관계를 넣지 않는다.** 질의 문장은 법제처 서버로 전송된다. 특히 `search_situation` 은 사용자 문장을 그대로 넣게 설계돼 있으므로, 고객 사안은 법률 쟁점만 일반적인 말로 바꿔서 묻는다.

## 무엇에 쓰나

- 현행 조문 조회(`get_article`), 법령명·본문 검색, 인용이 실제로 있는지 확인(`verify_citations`)
- 세법 밖 법령: 민법, 근로기준법, 4대보험 관련 법령 등
- 별표·서식 목록과 본문(`get_attached_form`), 판례 검색, 조례
- 없는 것: 국세청 예규·질의회신, 조세심판 재결례, 법령해석례, 기본통칙. 이것들은 korean-tax 를 쓴다.

## 연결과 해제

- Claude Code: `claude mcp add --scope user --transport http law-mcp https://www.law.go.kr/lawmcp` / 해제 `claude mcp remove law-mcp -s user`
- Codex: `codex mcp add law-mcp --url https://www.law.go.kr/lawmcp` / 해제 `codex mcp remove law-mcp`

## 미확인

MCP 전용 이용약관·호출 한도·캐시 허용 여부, 별표 본문이 표로 온전히 오는지.
