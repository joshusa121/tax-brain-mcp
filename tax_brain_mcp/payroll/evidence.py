"""Openhago docs/01 R1·R2·부록의 기록만 사용한다. 실행 중 조회 없음."""

from datetime import date

from pydantic import model_validator

from ..envelope import Basis, EvidenceEnvelope, ReferenceDates

DISCLAIMER = "지급 시 원천징수할 세액의 계산이며 연말정산 결과가 아니다. 세무 자문이 아니다."
SCOPE = "2026년 지급분 국내 거주 상용근로자의 정상 월 급여 간이세액표(2026-01·2026-03 두 판)"


class PayrollEnvelope(EvidenceEnvelope):
    @model_validator(mode="after")
    def flag_dates(self):
        # Same envelope schema, without the inheritance-only death-date warnings.
        # The vendor selects the version by its withholding application period.
        return self


def basis(law, article, version, checked, method, url):
    return Basis(
        종류="조문", 법령=law, 조항=article, 시행본=version, 원문확인일=checked,
        확인방법=method, 출처="법제처 국가법령정보센터", 링크=url,
        인용문=f"{law} {article} · {version or '개별 시행본 미확인'} 시행본 · {checked} 원문 확인",
    )


def envelop(result, metadata, fact, unknown):
    primary = basis("소득세법 시행령", "별표 2", metadata["개정령 시행일"],
                    metadata["확인일"], metadata["확인 방법"], metadata["출처 URL"])
    method = "Openhago 요구사항 R1·R2·부록 원문 확인 기록(2026-12-01); 실행 중 재확인 없음"
    # Only S06 supplies an individual effective date. Never substitute the table's date.
    provisions = [
        ("소득세법", "제86조", None, "https://www.law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1021862055"),
        ("지방세법", "제103조의13", "2026-01-01", "https://www.law.go.kr/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=1000226371"),
        ("국고금 관리법", "제47조", None, "https://www.law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1030471335"),
        ("지방세기본법", "제59조", None, "https://www.law.go.kr/LSW/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=1000577035"),
    ]
    bases = [primary, *(basis(law, article, version, "2026-12-01", method, url)
                         for law, article, version, url in provisions)]
    missing = [*unknown, *(f"{law} {article}: 원본 문서에 개별 시행일 미기재(시행본 미확인)"
                          for law, article, version, _ in provisions if version is None)]
    return PayrollEnvelope(
        결과=result, 근거=bases,
        기준일=ReferenceDates(사실기준일=fact, 법령시행본=metadata["개정령 시행일"],
                           원문확인일=metadata["확인일"], 응답일=date.today()),
        미확인=missing, 미반영=["상여·학자금·세액감면·종된 근무지·비거주자 특례", "사회보험·비과세 판정·연말정산"],
        적용범위=SCOPE, 안내=DISCLAIMER,
    ).model_dump(mode="json")
