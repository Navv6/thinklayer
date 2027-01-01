"""개발 기록과 사람이 등록한 문서 폴더에서 단어로 찾는다."""
import os
import re
import threading
from pathlib import Path

from .base import Reader

SUFFIXES = (".md", ".txt")
MAX_FILES, MAX_BYTES, PAGE = 5000, 1_000_000, 20_000
TYPES = ("document", "decision", "failure", "knowledge_gap")
_cache = {}
_lock = threading.Lock()


def sections(text):
    """제목 단위로 나눈다. 코드 블록 안의 #은 제목이 아니다."""
    out, title, line, body, fence = [], "", 1, [], ""
    for n, row in enumerate(text.splitlines(), 1):
        mark = re.match(r" {0,3}(`{3,}|~{3,})", row)
        if mark:
            if not fence:
                fence = mark[1]
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence):
                fence = ""
        head = None if fence or mark else re.match(r"#{1,6}\s+(.+?)\s*#*$", row)
        if head:
            out.append((title, line, "\n".join(body)))
            title, line, body = head[1], n, []
        else:
            body.append(row)
    out.append((title, line, "\n".join(body)))
    return [s for s in out if s[0] or s[2].strip()]


def files(root):
    """숨김 폴더와 폴더 밖을 가리키는 링크는 읽지 않는다."""
    root, n = Path(root).resolve(), 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__"))
        for name in sorted(names):
            path = Path(folder, name)
            if name.startswith(".") or path.suffix.lower() not in SUFFIXES or not path.resolve().is_relative_to(root):
                continue
            if path.stat().st_size <= MAX_BYTES:
                n += 1
                if n > MAX_FILES:
                    return
                yield path


def load(path):
    stat = path.stat()
    key, stamp = str(path), (stat.st_mtime_ns, stat.st_size)
    with _lock:
        hit = _cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    parts = sections(path.read_text(encoding="utf-8-sig", errors="replace"))
    with _lock:
        if len(_cache) >= MAX_FILES:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (stamp, parts)
    return parts


def score(words, title, body):
    """(맞은 단어 수, 점수). 제목에 있는 단어를 더 높게 본다."""
    title, body = title.casefold(), body.casefold()
    hits = [(3 * (w in title)) + min(body.count(w), 5) for w in words]
    return sum(h > 0 for h in hits), sum(hits)


def excerpt(words, body, size=400):
    low = body.casefold()
    at = min((i for i in (low.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - size // 4)
    return body[start:start + size].strip()


class Knowledge(Reader):
    def _sources(self, cur):
        return cur.execute("SELECT key,name,location,origin FROM public.sources WHERE area='knowledge' "
                           "AND workspace_id=public.current_workspace_id() ORDER BY key").fetchall()

    def sources(self):
        with self.read() as cur:
            rows = self._sources(cur)
        out = []
        for r in rows:
            ok = Path(r["location"]).is_dir()
            n = sum(1 for _ in files(r["location"])) if ok else 0
            out.append({"key": r["key"], "name": r["name"], "origin": r["origin"], "available": ok,
                        "documents": n, "truncated": n >= MAX_FILES})
        return out

    def _records(self, cur, pid, types, likes):
        arg = {"p": pid, "q": likes}
        scope = "workspace_id=public.current_workspace_id() AND (%(p)s::bigint IS NULL OR {0}.project_id=%(p)s)"
        if "decision" in types:
            yield from cur.execute(f"""
                SELECT 'decision' AS type,p.key AS project,i.key AS ref,v.title,
                       concat_ws(E'\\n',v.content,v.rationale) AS body,'confirmed' AS state,v.created_at
                FROM public.items i JOIN public.item_revisions v ON v.item_id=i.id AND v.revision=i.confirmed_revision
                JOIN public.projects p ON p.id=i.project_id WHERE i.{scope.format('i')} AND v.action='set'
                AND concat_ws(E'\\n',v.title,v.content,v.rationale) ILIKE ANY(%(q)s) ORDER BY v.created_at DESC LIMIT 500
            """, arg).fetchall()
        if "failure" in types:
            yield from cur.execute(f"""
                SELECT 'failure' AS type,p.key AS project,f.id::text AS ref,f.title,
                       concat_ws(E'\\n',f.detail,f.reproduce,'해결: '||f.fix_title,f.fix_detail) AS body,f.state,f.created_at
                FROM public.failures f JOIN public.projects p ON p.id=f.project_id WHERE f.{scope.format('f')}
                AND concat_ws(E'\\n',f.title,f.detail,f.reproduce,f.fix_title,f.fix_detail) ILIKE ANY(%(q)s)
                ORDER BY f.id DESC LIMIT 500
            """, arg).fetchall()
        if "knowledge_gap" in types:
            yield from cur.execute(f"""
                SELECT 'knowledge_gap' AS type,p.key AS project,e.id::text AS ref,e.title,e.detail AS body,
                       NULL AS state,e.created_at
                FROM public.events e JOIN public.projects p ON p.id=e.project_id WHERE e.{scope.format('e')}
                AND e.kind='knowledge_gap' AND concat_ws(E'\\n',e.title,e.detail) ILIKE ANY(%(q)s)
                ORDER BY e.id DESC LIMIT 500
            """, arg).fetchall()

    def search(self, query, types=None, project=None, limit=10):
        words = list(dict.fromkeys(query.casefold().split()))[:12]
        types = types or list(TYPES)
        if not words:
            raise ValueError("검색어가 필요합니다.")
        if set(types) - set(TYPES):
            raise ValueError("types는 " + ", ".join(TYPES) + "에서 고르세요.")
        likes = ["%" + re.sub(r"([\\%_])", r"\\\1", w) + "%" for w in words]
        found = []
        with self.read() as cur:
            pid = self.project_id(cur, project) if project else None
            sources = self._sources(cur) if "document" in types else []
            for r in self._records(cur, pid, types, likes):
                body = r.pop("body")
                found.append((score(words, r["title"], body), {**r, "excerpt": excerpt(words, body)}))
        skipped = []
        for s in sources:
            root = Path(s["location"])
            if not root.is_dir():
                skipped.append(s["key"])
                continue
            for path in files(root):
                rel = path.resolve().relative_to(root.resolve()).as_posix()
                try:
                    parts = load(path)
                except OSError:
                    skipped.append(f"{s['key']}/{rel}")
                    continue
                for title, line, body in parts:
                    points = score(words, f"{title} {rel}", body)
                    if points[0]:
                        found.append((points, {"type": "document", "source": s["key"], "path": rel, "line": line,
                                               "title": title or rel, "origin": s["origin"],
                                               "excerpt": excerpt(words, body)}))
        # 모든 단어가 맞은 결과가 있으면 그것만 돌려준다
        full = [x for x in found if x[0][0] == len(words)]
        ranked = sorted(full or found, key=lambda x: x[0], reverse=True)
        return {"match": "all" if full else "partial" if found else "none", "total": len(ranked),
                "results": [r for _, r in ranked[:max(1, min(limit, 50))]], "unavailable": skipped}

    def document(self, source, path, offset=0):
        with self.read() as cur:
            row = next((s for s in self._sources(cur) if s["key"] == source), None)
        if not row:
            raise ValueError("등록한 문서 폴더가 아닙니다.")
        root = Path(row["location"]).resolve()
        # 목록에 나온 문서만 연다. 숨김 파일과 폴더 밖의 경로는 목록에 없다
        target = next((p for p in files(root) if p.relative_to(root).as_posix() == path), None)
        if not target or offset < 0:
            raise ValueError("문서를 찾을 수 없습니다.")
        text = target.read_text(encoding="utf-8-sig", errors="replace")
        end = offset + PAGE
        return {"source": source, "path": path, "origin": row["origin"], "text": text[offset:end],
                "next_offset": end if end < len(text) else None}

    def topics(self, project=None):
        """모르는 것으로 기록한 개념과 이미 있는 문서. Curio 학습 주제 후보다."""
        with self.read() as cur:
            pid = self.project_id(cur, project) if project else None
            rows = cur.execute("""
                SELECT p.key AS project,e.id,e.title,e.detail,e.created_at FROM public.events e
                JOIN public.projects p ON p.id=e.project_id WHERE e.workspace_id=public.current_workspace_id()
                AND (%(p)s::bigint IS NULL OR e.project_id=%(p)s) AND e.kind='knowledge_gap' ORDER BY e.id DESC LIMIT 30
            """, {"p": pid}).fetchall()
        for r in rows:
            hit = self.search(r["title"], ["document"], limit=3)
            r["documents"] = [{k: d[k] for k in ("source", "path", "line", "title")} for d in hit["results"]] if hit["match"] == "all" else []
        return rows
