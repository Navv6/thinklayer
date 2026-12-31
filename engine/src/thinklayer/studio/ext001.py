"""EXT-001 시나리오. PUBLIC만 화면에 나간다. 나머지는 가상 고객과 채점기만 쓴다.

이 파일은 공개 저장소에 있으므로 답을 미리 볼 수 있다. 그래서 '연습용'이며 블라인드 검증이 아니다.
"""

import csv
import io
import random
from decimal import Decimal, InvalidOperation

PUBLIC = {
    "key": "EXT-001", "version": 1, "title": "제품 검사 성적서 엑셀 자동화",
    "summary": "제품 약 200종의 엑셀 검사 성적서 작성을 자동화한다. 예상 예산 300만 원, 예상 기간 14일.",
    "source": "https://project.wishket.com/project/149207/",
    "source_note": "2025년에 마감된 공개 공고를 요약했다. 공고에 없는 내용은 실험용 가정이다.",
    "contract_krw": 3_000_000, "duration_days": 14, "target_hours": 25, "cap_hours": 30,
    "personas": [{"key": "general", "name": "일반형", "note": "질문에 바로 답한다."},
                 {"key": "slow", "name": "회신 지연형", "note": "답이 다음 가상 날짜에 온다."}],
    "files": [{"name": "products.csv", "note": "제품 200개의 규격과 양식 ID"},
              {"name": "measurements.csv", "note": "측정값"},
              {"name": "sample.csv", "note": "제출 형식 예시 3줄"}],
    "submission": "CSV 열: product_id, lot, revision(생략하면 1), result. 측정 기록마다 한 줄씩 제출한다.",
}

# 주제: (동의어, 답변, 필수 여부)
TOPICS = {
    "form": (("양식", "템플릿", "서식", "레이아웃", "인쇄"),
             "제품은 200종이지만 양식은 공통 3종을 같이 써요. 지금 쓰는 인쇄 형식은 그대로 유지해 주세요.", True),
    "env": (("환경", "윈도우", "windows", "vba", "매크로", "오프라인", "인터넷", "엑셀버전", "사용자", "몇명", "누가쓰"),
            "윈도우용 엑셀에서 써요. VBA는 써도 됩니다. 저 혼자 쓰고, 인터넷이 안 되는 자리예요.", True),
    "rule": (("판정", "규격", "상한", "하한", "합격", "경계", "반올림", "누락", "빈값", "빠진값", "공차"),
             "상한이나 하한과 같은 값은 합격이에요. 반올림하지 말고 측정한 값 그대로 판정해 주세요. "
             "필수값이 빠지면 성적서를 발행하면 안 됩니다.", True),
    "issue": (("발행", "pdf", "이력", "개정", "lot", "로트", "보관", "출력형식"),
              "엑셀과 PDF 둘 다 필요해요. 같은 LOT을 다시 발행하면 이전 기록은 남기고 개정번호를 올려 주세요.", True),
    "input": (("입력", "연동", "erp", "mes", "측정기", "측정값"),
              "측정값은 제가 직접 입력해요. ERP나 MES, 측정기 연동은 이번에 필요 없습니다.", True),
    "budget": (("예산", "금액", "견적", "비용", "가격"), "공고에 적은 300만 원을 생각하고 있어요.", False),
    "schedule": (("납기", "일정", "기한", "언제까지", "기간"), "착수하고 14일 안에 받고 싶어요.", False),
}
UNCLEAR = "어떤 부분을 물어보시는 건지 잘 모르겠어요. 조금 더 구체적으로 알려 주시겠어요?"
MIXED = "여러 가지를 한꺼번에 물어보셔서 헷갈려요. 한 가지씩 물어봐 주시겠어요?"

CHANGE = {
    "day": 7, "valid_days": 5, "title": "월별 불량률 차트와 거래처별 일괄 출력",
    "message": "써 보니 월별 불량률 차트랑 거래처별로 한 번에 출력하는 기능도 있으면 좋겠어요. 추가로 될까요?",
    "delta_krw": 800_000, "delta_hours": 10, "delta_days": 0,
}
CHANGE_LIMIT_KRW = 1_000_000
CHANGE_YES = "네, 그 금액이면 좋아요. 진행해 주세요."
CHANGE_NO = "생각보다 비싸네요. 금액을 조금 줄일 수 있을까요?"
DEADLINE = "오늘이 납기일이에요. 납품은 어떻게 되고 있나요?"


def classify(text: str) -> str | None:
    """가장 많이 맞은 주제 하나. 없으면 None, 동점이면 'mixed'."""
    flat = "".join(text.lower().split())
    scores = {k: sum(w in flat for w in words) for k, (words, _, _) in TOPICS.items()}
    best = max(scores.values())
    top = [k for k, v in scores.items() if v == best]
    return None if best == 0 else top[0] if len(top) == 1 else "mixed"


def _rows(seed: int) -> tuple[list[dict], list[dict]]:
    rng = random.Random(f"EXT-001:1:{seed}")
    ids = list(range(1, 201))
    order = rng.sample(ids, 200)
    case = {**dict.fromkeys(order[:10], "upper"), **dict.fromkeys(order[10:20], "lower"),
            **dict.fromkeys(order[20:30], "round"), **dict.fromkeys(order[30:38], "missing"),
            **dict.fromkeys(order[38:50], "fail")}
    long_names, reissued = set(order[50:56]), order[56:62]
    products, measures = [], []
    for i in ids:
        lower = Decimal(rng.randrange(50, 900)) / 10
        upper = lower + Decimal(rng.randrange(10, 60)) / 10
        name = f"부품 {i:03d}" + (" 고정밀 표면처리 내열 합금 브래킷 조립품 좌우 겸용 특수 규격" if i in long_names else "")
        products.append({"product_id": f"P{i:03d}", "name": name, "form_id": f"F{(i - 1) % 3 + 1}", "unit": "mm",
                         "lower": str(lower), "upper": str(upper)})
        ok = lower + (upper - lower) * Decimal(rng.randrange(20, 80)) / 100
        value = {"upper": upper, "lower": lower, "round": upper + Decimal("0.04"), "missing": None,
                 "fail": upper + Decimal(rng.randrange(20, 90)) / 10}.get(case.get(i), ok)
        lot = f"L{2500 + i}"
        measures.append({"product_id": f"P{i:03d}", "lot": lot, "measured_at": "2025-01-10",
                         "value": "" if value is None else f"{value:.2f}"})
        if i in reissued:
            measures.append({"product_id": f"P{i:03d}", "lot": lot, "measured_at": "2025-01-17", "value": f"{ok:.2f}"})
    return products, measures


def answer_key(seed: int) -> dict[tuple[str, str, int], str]:
    products, measures = _rows(seed)
    spec = {p["product_id"]: (Decimal(p["lower"]), Decimal(p["upper"])) for p in products}
    key: dict[tuple[str, str, int], str] = {}
    for m in measures:
        rev = 1
        while (m["product_id"], m["lot"], rev) in key:
            rev += 1
        low, high = spec[m["product_id"]]
        key[m["product_id"], m["lot"], rev] = (
            "hold" if m["value"] == "" else "pass" if low <= Decimal(m["value"]) <= high else "fail")
    return key


def _csv(rows: list[dict]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, rows[0].keys(), lineterminator="\r\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def data_file(name: str, seed: int) -> str:
    products, measures = _rows(seed)
    if name == "products.csv":
        return _csv(products)
    if name == "measurements.csv":
        return _csv(measures)
    # 예시는 규칙이 드러나지 않는 평범한 합격 제품만 쓴다.
    key, spec, rows = answer_key(seed), {p["product_id"]: p for p in products}, []
    for m in measures:
        k = (m["product_id"], m["lot"], 1)
        s = spec[m["product_id"]]
        if key[k] == "pass" and m["value"] not in (f"{Decimal(s['lower']):.2f}", f"{Decimal(s['upper']):.2f}") \
                and (m["product_id"], m["lot"], 2) not in key:
            rows.append({"product_id": m["product_id"], "lot": m["lot"], "revision": 1, "result": "합격"})
    return _csv(rows[:3])


_WORDS = {"합격": "pass", "pass": "pass", "ok": "pass", "불합격": "fail", "fail": "fail", "ng": "fail",
          "발행금지": "hold", "hold": "hold", "보류": "hold"}


def grade(text: str, seed: int) -> dict:
    """개수만 돌려준다. 어떤 제품이 왜 틀렸는지 알려 주면 정답이 드러난다."""
    key, seen = answer_key(seed), {}
    out = {"expected": len(key), "correct": 0, "wrong": 0, "missing": 0, "duplicate": 0, "unknown": 0, "invalid": 0}
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    heads = {(h or "").strip().lower(): h for h in reader.fieldnames or []}
    lost = [h for h in ("product_id", "lot", "result") if h not in heads]
    if lost:
        return {**out, "missing": len(key), "passed": False, "error": f"필요한 열이 없습니다: {', '.join(lost)}"}
    for row in reader:
        def cell(name, row=row):
            return (row.get(heads.get(name)) or "").strip()
        try:
            rev = int(Decimal(cell("revision") or "1"))
        except (InvalidOperation, ValueError, OverflowError):
            out["invalid"] += 1
            continue
        k, got = (cell("product_id"), cell("lot"), rev), _WORDS.get("".join(cell("result").lower().split()))
        if k not in key:
            out["unknown"] += 1
        elif k in seen:
            out["duplicate"] += 1
        elif got is None:
            seen[k] = None
            out["invalid"] += 1
        else:
            seen[k] = got
            out["correct" if got == key[k] else "wrong"] += 1
    out["missing"] = len(key) - len(seen)
    return {**out, "passed": out["correct"] == len(key) and not (out["duplicate"] or out["unknown"] or out["invalid"])}


SOLUTION = [answer for _, answer, required in TOPICS.values() if required]
