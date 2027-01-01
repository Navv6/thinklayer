"""등록한 파일과 공개 API를 SQLite로 읽는다. 원본은 바꾸지 않는다."""
import csv
import hashlib
import io
import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .base import Reader

MAX_FILE, MAX_SQLITE, MAX_ROWS = 50_000_000, 500_000_000, 200_000
SECONDS, RESULT_ROWS, CELL = 5, 500, 2000
# 앞자리 0이 있는 값(종목 코드 등)은 숫자로 바꾸지 않는다
NUMBER = re.compile(r"[+-]?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?")
_web = {}
_lock = threading.Lock()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url):
    """사람이 등록한 https 주소에 GET만 보낸다. 5분 동안 다시 쓴다."""
    with _lock:
        hit = _web.get(url)
    if hit and hit[0] > time.monotonic():
        return hit[1:]
    try:
        with build_opener(NoRedirect).open(Request(url, headers={"User-Agent": "Data-MCP"}), timeout=10) as r:
            raw = r.read(MAX_FILE + 1)
    except HTTPError as e:
        raise ValueError(f"API가 HTTP {e.code}로 응답했습니다.") from None
    if len(raw) > MAX_FILE:
        raise ValueError("자료가 50MB를 넘습니다.")
    at = datetime.now(UTC).isoformat()
    with _lock:
        if len(_web) >= 8:
            _web.pop(next(iter(_web)))
        _web[url] = (time.monotonic() + 300, raw, at)
    return raw, at


def text(raw):
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("UTF-8 또는 CP949 자료만 읽습니다.")


def from_csv(raw):
    csv.field_size_limit(1_000_000)
    try:
        rows = csv.reader(io.StringIO(text(raw)), strict=True)
        head = next(rows, None)
        if not head:
            raise ValueError("CSV가 비어 있습니다.")
        body = []
        for r in rows:
            if not r:
                continue
            if len(r) != len(head):
                raise ValueError(f"CSV {rows.line_num}번째 줄의 열 수가 머리글과 다릅니다.")
            body.append([None if not v.strip() else v for v in r])
            if len(body) > MAX_ROWS:
                raise ValueError("행이 20만 개를 넘습니다. SQLite로 바꿔 등록하세요.")
    except csv.Error:
        raise ValueError("CSV 형식이 올바르지 않습니다.") from None
    for i in range(len(head)):
        values = [r[i] for r in body if r[i] is not None]
        if values and all(NUMBER.fullmatch(v.strip()) for v in values):
            for r in body:
                if r[i] is not None:
                    r[i] = float(r[i]) if "." in r[i] else int(r[i])
    return head, body


def from_json(raw):
    try:
        doc = json.loads(text(raw))
    except json.JSONDecodeError:
        raise ValueError("JSON 형식이 올바르지 않습니다.") from None
    if isinstance(doc, dict):
        lists = [v for v in doc.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        doc = lists[0] if len(lists) == 1 else [doc]
    if not isinstance(doc, list) or not doc or not all(isinstance(r, dict) for r in doc):
        raise ValueError("객체 목록인 JSON만 읽습니다.")
    if len(doc) > MAX_ROWS:
        raise ValueError("행이 20만 개를 넘습니다. SQLite로 바꿔 등록하세요.")
    head = list(dict.fromkeys(k for r in doc for k in r))

    def cell(v):
        if isinstance(v, (dict, list)) or isinstance(v, int) and abs(v) >= 2**63:
            return json.dumps(v, ensure_ascii=False)
        return v
    return head, [[cell(r.get(k)) for k in head] for r in doc]


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def into_memory(head, body):
    names, seen = [], set()
    for i, h in enumerate(head, 1):
        name = base = h.strip() or f"column_{i}"
        n = 2
        while name.casefold() in seen:  # SQLite는 열 이름의 대소문자를 구분하지 않는다
            name, n = f"{base}_{n}", n + 1
        seen.add(name.casefold())
        names.append(name)
    if len(names) > 500:
        raise ValueError("열이 500개를 넘습니다.")
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE data ({', '.join(map(quote, names))})")
    conn.executemany(f"INSERT INTO data VALUES ({', '.join('?' * len(names))})", body)
    return conn


def guard(conn):
    """읽기만 허용하고 오래 걸리거나 큰 값을 만드는 질의를 멈춘다."""
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}

    def authorize(action, a, b, *_):
        if action in allowed or action == sqlite3.SQLITE_FUNCTION and b.lower() != "load_extension":
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    conn.set_authorizer(authorize)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
    end = time.monotonic() + SECONDS
    conn.set_progress_handler(lambda: time.monotonic() > end, 10_000)


def shown(v):
    if isinstance(v, bytes):
        return f"<{len(v)} bytes>"
    return v[:CELL] + "…" if isinstance(v, str) and len(v) > CELL else v


class Data(Reader):
    def _rows(self):
        with self.read() as cur:
            return cur.execute("SELECT key,name,kind,location,origin FROM public.sources WHERE area='data' "
                               "AND workspace_id=public.current_workspace_id() ORDER BY key").fetchall()

    @staticmethod
    def _place(r):
        """주소의 질의 문자열에는 키가 들어 있을 수 있어 보여 주지 않는다."""
        if r["kind"] != "https":
            return Path(r["location"]).name
        u = urlsplit(r["location"])
        return f"https://{u.hostname}{u.path}"

    def sources(self):
        return [{"key": r["key"], "name": r["name"], "kind": r["kind"], "origin": r["origin"], "place": self._place(r),
                 "available": None if r["kind"] == "https" else Path(r["location"]).is_file()} for r in self._rows()]

    def _open(self, key):
        r = next((x for x in self._rows() if x["key"] == key), None)
        if not r:
            raise ValueError("등록한 데이터가 아닙니다.")
        if r["kind"] == "https":
            raw, at = fetch(r["location"])
        else:
            path = Path(r["location"])
            if not path.is_file():
                raise ValueError("파일이 없습니다. Studio에서 위치를 확인하세요.")
            stat = path.stat()
            at = datetime.fromtimestamp(stat.st_mtime, UTC).isoformat()
            if stat.st_size > (MAX_SQLITE if r["kind"] == "sqlite" else MAX_FILE):
                raise ValueError("파일이 너무 큽니다.")
            if r["kind"] == "sqlite":
                with path.open("rb") as f:
                    digest = hashlib.file_digest(f, "sha256").hexdigest()
                conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
                return conn, self._proof(r, digest, at)
            raw = path.read_bytes()
        is_json = r["kind"] == "json" or r["kind"] == "https" and raw.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] in (b"[", b"{")
        conn = into_memory(*(from_json if is_json else from_csv)(raw))
        return conn, self._proof(r, hashlib.sha256(raw).hexdigest(), at)

    def _proof(self, r, digest, at):
        return {"source": r["key"], "origin": r["origin"] or "미확인", "place": self._place(r), "sha256": digest, "as_of": at}

    def _run(self, key, fn):
        conn, proof = self._open(key)
        with closing(conn):
            try:
                tables = [x[0] for x in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                                                     "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                columns = {t: [(c[1], c[2]) for c in conn.execute(f"PRAGMA table_info({quote(t)})")] for t in tables}
                guard(conn)
                return {**fn(conn, columns), "provenance": proof}
            except sqlite3.OperationalError as e:
                raise ValueError("질의가 5초를 넘어 멈췄습니다." if "interrupt" in str(e) else f"질의를 확인하세요. {e}") from None
            except (sqlite3.ProgrammingError, sqlite3.Warning):
                raise ValueError("SELECT 문 하나만 쓸 수 있습니다.") from None
            except sqlite3.DatabaseError as e:
                raise ValueError("SELECT만 쓸 수 있습니다." if "authorized" in str(e) or "prohibited" in str(e)
                                 else "SQLite 자료를 읽을 수 없습니다.") from None

    def describe(self, key):
        def go(conn, columns):
            out = []
            for t, cols in columns.items():
                cur = conn.execute(f"SELECT * FROM {quote(t)} LIMIT 3")
                out.append({"table": t, "rows": conn.execute(f"SELECT count(*) FROM {quote(t)}").fetchone()[0],
                            "columns": [{"name": n, "type": k} if k else {"name": n} for n, k in cols],
                            "sample": [[shown(v) for v in r] for r in cur]})
            return {"tables": out}
        return self._run(key, go)

    def query(self, key, sql, limit=100):
        limit = max(1, min(limit, RESULT_ROWS))

        def go(conn, columns):
            cur = conn.execute(sql)
            if not cur.description:
                raise ValueError("SELECT 문 하나가 필요합니다.")
            rows = cur.fetchmany(limit + 1)
            return {"columns": [c[0] for c in cur.description], "rows": [[shown(v) for v in r] for r in rows[:limit]],
                    "truncated": len(rows) > limit}
        return self._run(key, go)

    def quality(self, key, table=None):
        """빈 값, 중복 행, 섞인 형식, 숫자의 범위. 이상 여부의 판단은 사용하는 쪽이 한다."""
        def go(conn, columns):
            t = table or (next(iter(columns)) if len(columns) == 1 else None)
            if t not in columns:
                raise ValueError("table을 지정하세요: " + ", ".join(columns))
            q, names = quote(t), [n for n, _ in columns[t]]
            total = conn.execute(f"SELECT count(*) FROM {q}").fetchone()[0]
            distinct = conn.execute(f"SELECT count(*) FROM (SELECT DISTINCT * FROM {q})").fetchone()[0]
            out, issues = [], []
            for n in names:
                c = quote(n)
                empty, kinds, unique, low, high = conn.execute(
                    f"SELECT sum({c} IS NULL OR trim({c})=''), group_concat(DISTINCT CASE WHEN {c} IS NULL OR trim({c})='' THEN NULL "
                    f"WHEN typeof({c}) IN ('integer','real') THEN 'number' ELSE typeof({c}) END), count(DISTINCT {c}), "
                    f"min(CASE WHEN typeof({c}) IN ('integer','real') THEN {c} END), "
                    f"max(CASE WHEN typeof({c}) IN ('integer','real') THEN {c} END) FROM {q}").fetchone()
                col = {"name": n, "empty": empty or 0, "distinct": unique, "types": sorted((kinds or "").split(",")) if kinds else []}
                if low is not None:
                    col |= {"min": low, "max": high}
                out.append(col)
                if total and empty == total:
                    issues.append(f"{n}: 값이 모두 비어 있음")
                elif empty:
                    issues.append(f"{n}: 빈 값 {empty}개")
                if len(col["types"]) > 1:
                    issues.append(f"{n}: 숫자와 문자가 섞임")
            if total > distinct:
                issues.insert(0, f"똑같은 행 {total - distinct}개")
            if not total:
                issues.insert(0, "행이 없음")
            return {"table": t, "rows": total, "duplicate_rows": total - distinct, "columns": out, "issues": issues}
        return self._run(key, go)
