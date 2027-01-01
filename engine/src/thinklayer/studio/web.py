"""Studio 웹 서버. 이 컴퓨터(loopback)에서만 열고, 시작할 때 출력한 접속 링크로 연 브라우저만 받는다."""

import hashlib
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import date
from importlib.resources import files
from urllib.parse import quote, urlsplit

import psycopg
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from ..store import StoreError
from . import ai_review, backup, core, demo, mcp_hub, plan, project_link, proposals, status, trace
from .collect import Collector
from .core import KINDS, Studio, jsonable
from .report import Report

STATUS = {"NOT_FOUND": 404, "INVALID": 422, "CONFLICT": 409, "FORBIDDEN": 403, "INCOMPLETE": 409, "TOO_LARGE": 413,
          "CONFIG": 503}
LOCAL = ("127.0.0.1", "localhost", "[::1]")
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
MAX_BODY = 50_000_000
# Windows는 레지스트리에서 파일 형식을 읽어 .js가 text/plain이 될 수 있다. 그러면 브라우저가 화면을 실행하지 않는다
for _type, _ext in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("font/woff2", ".woff2")):
    mimetypes.add_type(_type, _ext)


class Phones:
    """PC 화면에 띄운 일회용 번호로 휴대폰을 연결한다. 접속 키를 휴대폰으로 보내지 않기 위해서다.

    연결은 DB에 해시로 남아 Studio를 다시 켜도 이어진다. 파일에 두면 에이전트가 기기를 몰래 추가할 수 있다.
    """

    LIFE, TRIES, IDLE_DAYS = 300, 5, 30
    WS = "(SELECT id FROM public.workspaces WHERE key = %s)"

    def __init__(self, studio: Studio):
        self.studio, self.lock, self.code, self.until, self.left = studio, threading.Lock(), None, 0.0, 0

    @staticmethod
    def _hash(token: str) -> bytes:
        return hashlib.sha256(token.encode()).digest()

    def issue(self) -> dict:
        with self.lock:
            self.code, self.until, self.left = f"{secrets.randbelow(10**8):08d}", time.monotonic() + self.LIFE, self.TRIES
            return {"code": self.code, "seconds": self.LIFE}

    def redeem(self, given) -> str | None:
        digits = re.sub(r"[\s-]", "", str(given))
        with self.lock:
            if self.code is None or self.left <= 0 or time.monotonic() > self.until:
                return None
            self.left -= 1
            if not secrets.compare_digest(digits.encode(), self.code.encode()):
                return None
            self.code, token = None, secrets.token_urlsafe(32)
            with self.studio.tx() as cur:
                cur.execute("DELETE FROM studio.phones WHERE seen_at < now() - make_interval(days => %s)", [self.IDLE_DAYS])
                cur.execute(f"INSERT INTO studio.phones (workspace_id, token_hash) VALUES ({self.WS}, %s)", [self.studio.workspace, self._hash(token)])
            return token

    def known(self, token: str | None) -> bool:
        if not token:
            return False
        with self.studio.tx() as cur:
            row = cur.execute(f"SELECT id, seen_at < now() - interval '1 hour' AS stale FROM studio.phones WHERE workspace_id = {self.WS} "
                              "AND token_hash = %s AND seen_at >= now() - make_interval(days => %s)",
                              [self.studio.workspace, self._hash(token), self.IDLE_DAYS]).fetchone()
            if row and row["stale"]:
                cur.execute("UPDATE studio.phones SET seen_at = now() WHERE id = %s", [row["id"]])
            return row is not None

    def reset(self) -> dict:
        with self.lock, self.studio.tx() as cur:
            self.code = None
            return {"disconnected": cur.execute(f"DELETE FROM studio.phones WHERE workspace_id = {self.WS}", [self.studio.workspace]).rowcount}


def tailnet_host(value: str) -> str:
    host = value.strip().lower().removeprefix("https://").rstrip("/.")
    if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", host):
        raise ValueError("'기기이름.네트워크이름.ts.net' 형식의 Tailscale 주소를 입력하세요.")
    return host


def is_local(req: Request) -> bool:
    return re.sub(r":\d+$", "", req.headers.get("host", "")) in LOCAL


class Guard:
    """다른 사이트가 브라우저를 통해 이 서버를 읽거나 조작하지 못하게 한다(DNS 리바인딩, CSRF).

    접속 키가 없으면 API를 막는다. 같은 컴퓨터의 에이전트가 주소만 호출해 스스로 승인하는 일을 막기 위해서다.
    """

    def __init__(self, app, key: str, phones: Phones, remote_host: str | None = None):
        # remote_host는 사설망 프록시(Tailscale Serve)의 정확한 주소 하나다. 평소에는 비워 이 컴퓨터만 허용한다
        self.app, self.key, self.phones = app, key, phones
        self.hosts = (*LOCAL, remote_host) if remote_host else LOCAL

    def _same(self, given: str | None) -> bool:
        return secrets.compare_digest((given or "").encode(), self.key.encode())

    @staticmethod
    async def _small(req: Request) -> dict:
        """인증 전 요청이므로 짧은 본문만 읽는다."""
        raw = b""
        async for part in req.stream():
            raw += part
            if len(raw) > 200:
                return {}
        try:
            body = json.loads(raw)
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope, receive)
        host, origin = req.headers.get("host", ""), req.headers.get("origin")
        bad = re.sub(r":\d+$", "", host) not in self.hosts or (origin is not None and urlsplit(origin).netloc != host)
        if req.method not in ("GET", "HEAD") and not req.headers.get("content-type", "").startswith("application/json"):
            bad = True
        if bad:
            return await error("FORBIDDEN", "이 컴퓨터의 Studio 화면에서만 쓸 수 있습니다.", 403)(scope, receive, send)
        # 쿠키는 포트를 구분하지 않으므로 이름에 포트를 넣는다
        cookie = f"studio_{urlsplit('//' + host).port or 80}"
        flags = {"max_age": 60 * 60 * 24 * 30, "httponly": True, "samesite": "strict",
                 "secure": req.headers.get("x-forwarded-proto") == "https"}
        if scope["path"] == "/open" and self._same(req.query_params.get("key")):
            go = RedirectResponse("/", 303)
            go.set_cookie(cookie, self.key, **flags)
            return await go(scope, receive, send)
        if scope["path"] == "/api/phone/open" and req.method == "POST":
            given = (await self._small(req)).get("code", "")
            try:
                token = await run_in_threadpool(self.phones.redeem, given)
            except psycopg.OperationalError:
                return await db_down()(scope, receive, send)
            if not token:
                return await error("LOCKED", "번호가 다르거나 만료됐습니다. PC의 설정에서 새 번호를 만드세요.", 401)(scope, receive, send)
            go = JSONResponse({"ok": True})
            go.set_cookie(cookie, token, **{**flags, "max_age": 60 * 60 * 24 * 400})  # 실제 만료는 DB의 IDLE_DAYS가 정한다
            return await go(scope, receive, send)
        given = req.cookies.get(cookie)
        if scope["path"].startswith("/api/") and not self._same(given):
            try:
                known = await run_in_threadpool(self.phones.known, given)
            except psycopg.OperationalError:
                return await db_down()(scope, receive, send)
            if not known:
                return await error("LOCKED", "터미널에 출력된 접속 링크로 다시 열어 주세요.", 401)(scope, receive, send)

        async def secure(msg):
            if msg["type"] == "http.response.start":
                msg["headers"] = [*msg["headers"], (b"content-security-policy", CSP.encode()), (b"x-content-type-options", b"nosniff"),
                                  (b"referrer-policy", b"no-referrer")]
                if scope["path"].startswith("/api/"):
                    msg["headers"].append((b"cache-control", b"no-store"))
            await send(msg)
        await self.app(scope, receive, secure)


def error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status)


def db_down() -> JSONResponse:
    return error("DB_UNAVAILABLE", "데이터베이스에 연결하지 못했습니다. 실행 중인지 확인하세요.", 503)


def _explain(e: ValidationError) -> str:
    return " / ".join(f"{'.'.join(map(str, x['loc'])) or '입력'}: {x['msg']}" for x in e.errors()[:3])


def create_app(studio: Studio, key: str, remote_host: str | None = None) -> Starlette:
    report, routes, phones, collector = Report(studio), [], Phones(studio), Collector(studio)

    def api(path: str, method: str = "GET"):
        """함수는 (요청, 본문)을 받는 동기 함수다. DB 작업이라 스레드에서 돌린다."""
        def wrap(fn):
            async def endpoint(req: Request) -> Response:
                body = {}
                try:
                    if method != "GET":
                        raw = await req.body()
                        if len(raw) > MAX_BODY:
                            raise StoreError("TOO_LARGE", "파일이 너무 큽니다.")
                        body = json.loads(raw or b"{}")
                        if not isinstance(body, dict):
                            raise StoreError("INVALID", "요청 형식이 올바르지 않습니다.")
                    out = await run_in_threadpool(fn, req, body)
                    return out if isinstance(out, Response) else JSONResponse(jsonable(out))
                except StoreError as e:
                    return error(e.code, str(e).split(": ", 1)[1], STATUS.get(e.code, 400))
                except ValidationError as e:
                    return error("INVALID", f"입력값을 확인하세요. {_explain(e)}", 422)
                except (ValueError, KeyError, TypeError) as e:
                    return error("INVALID", f"입력값을 확인하세요. {type(e).__name__}", 422)
                except psycopg.OperationalError:
                    return db_down()
            routes.append(Route(path, endpoint, methods=[method]))
            return fn
        return wrap

    def pid(req: Request, name: str = "id") -> int:
        return int(req.path_params[name])

    def download(text: str, name: str) -> Response:
        return Response(text.encode(), media_type="text/csv; charset=utf-8" if name.endswith(".csv") else "application/octet-stream",
                        headers={"content-disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    # 조회
    api("/api/session")(lambda r, b: {**report.session(), "phone_url": f"https://{remote_host}" if remote_host and is_local(r) else None})
    api("/api/home")(lambda r, b: report.home(r.query_params.get("show", "real"), r.query_params.get("period", "week")))
    api("/api/projects")(lambda r, b: report.projects(r.query_params.get("show", "real")))
    api("/api/projects/{id:int}")(lambda r, b: report.project(pid(r), int(r.query_params["run"]) if r.query_params.get("run") else None))
    api("/api/inbox")(lambda r, b: studio.inbox())
    api("/api/calendar")(lambda r, b: report.calendar(date.fromisoformat(r.query_params["week"])))
    api("/api/analytics")(lambda r, b: report.analytics(r.query_params["month"], r.query_params.get("show", "real")))

    def ids(r):
        return [int(x) for x in r.query_params.get("ids", "").split(",") if x]
    api("/api/benchmarks")(lambda r, b: report.benchmark(ids(r)))
    api("/api/benchmarks.csv")(lambda r, b: download(report.benchmark_csv(ids(r)), "benchmark.csv"))

    # 프로젝트와 실행
    api("/api/projects", "POST")(lambda r, b: studio.create_project(core.NewProject(**b)))
    api("/api/projects/{id:int}", "PATCH")(lambda r, b: studio.patch_project(pid(r), core.ProjectPatch(**b)))
    api("/api/projects/{id:int}", "DELETE")(lambda r, b: studio.delete_project(pid(r)))
    api("/api/projects/{id:int}/contents")(lambda r, b: studio.project_contents(pid(r)))
    @api("/api/projects/{id:int}/project-mcp")
    def project_report(r, b):
        return project_link.report(studio, pid(r), int(r.query_params["run"]), r.query_params.get("date"))

    @api("/api/projects/{id:int}/project-mcp", "PATCH")
    def project_config(r, b):
        if not is_local(r):
            raise StoreError("FORBIDDEN", "PC에서만 공유 설정을 변경할 수 있습니다.")
        return project_link.configure(studio, pid(r), project_link.Settings(**b))

    # 나머지 MCP의 자료와 공유. 바꾸는 것은 PC에서만 한다
    def on_pc(fn):
        def run(r, b):
            if not is_local(r):
                raise StoreError("FORBIDDEN", "PC에서만 MCP 설정을 변경할 수 있습니다.")
            return fn(r, b)
        return run
    api("/api/status")(lambda r, b: status.overview(studio, collector))
    api("/api/status/probe", "POST")(on_pc(lambda r, b: status.probe(studio)))
    api("/api/mcp")(lambda r, b: mcp_hub.overview(studio))
    api("/api/mcp/sources", "POST")(on_pc(lambda r, b: mcp_hub.add_source(studio, mcp_hub.Source(**b))))
    api("/api/mcp/sources/{id:int}", "DELETE")(on_pc(lambda r, b: mcp_hub.remove_source(studio, pid(r))))
    api("/api/mcp/projects/{id:int}", "PATCH")(on_pc(lambda r, b: mcp_hub.share(studio, pid(r), mcp_hub.Share(**b))))
    api("/api/mcp/projects/{id:int}/quality")(lambda r, b: mcp_hub.quality(studio, pid(r)))
    api("/api/mcp/knowledge")(lambda r, b: mcp_hub.knowledge(studio, r.query_params.get("q", "")))
    api("/api/mcp/data/{key}")(lambda r, b: mcp_hub.data(studio, r.path_params["key"], r.query_params.get("table")))

    tracking = "/api/runs/{id:int}/tasks/{tid:int}/trace"
    api("/api/runs/{id:int}/plan", "POST")(lambda r, b: plan.save(studio, pid(r), plan.Forecast(**b)))
    @api("/api/runs/{id:int}/plan/ai", "POST")
    def configure_ai(r, b):
        if not is_local(r):
            raise StoreError("FORBIDDEN", "자동 검토 설정은 PC의 Studio에서 변경하세요.")
        return ai_review.configure(studio, pid(r), ai_review.Setting(**b))

    api("/api/runs/{id:int}/plan/{tid:int}", "POST")(
        lambda r, b: plan.review(studio, pid(r), pid(r, "tid"), plan.Review(**b)))
    api(tracking)(lambda r, b: trace.trace(studio, pid(r), pid(r, "tid")))
    api(tracking, "POST")(lambda r, b: trace.trace(studio, pid(r), pid(r, "tid"), b))
    draft = "/api/runs/{id:int}/drafts/{phase}"
    api(draft)(lambda r, b: proposals.read(studio, pid(r), r.path_params["phase"]))
    api(draft, "POST")(lambda r, b: proposals.change(studio, pid(r), r.path_params["phase"], b))
    api("/api/runs/{id:int}", "PATCH")(lambda r, b: studio.patch_run(pid(r), core.RunPatch(**b)))
    api("/api/runs/{id:int}/replicate", "POST")(lambda r, b: studio.replicate(pid(r), core.Replicate(**b)))
    api("/api/runs/{id:int}/status", "POST")(lambda r, b: studio.transition(pid(r), b["to"], b.get("reason", "")))
    api("/api/runs/{id:int}/accept", "POST")(lambda r, b: studio.accept(pid(r)))
    api("/api/runs/{id:int}/hold", "POST")(lambda r, b: studio.hold(pid(r), b["kind"], bool(b["on"])))
    api("/api/runs/{id:int}/artifacts", "POST")(lambda r, b: studio.add_artifact(pid(r), core.Artifact(**b)))
    api("/api/artifacts/{id:int}")(lambda r, b: (lambda a: download(a["content"], a["name"]))(studio.artifact(pid(r))))
    api("/api/screens/{id:int}")(lambda r, b: (lambda x: Response(bytes(x["image"]), media_type=x["mime"]))(studio.screen(pid(r))))
    api("/api/tests/{id:int}/results", "POST")(lambda r, b: studio.add_result(pid(r), core.TestResult(**b)))
    api("/api/changes/{id:int}/decision", "POST")(lambda r, b: studio.decide_change(pid(r), **b))
    api("/api/proposals/decision", "POST")(lambda r, b: studio.decide_proposal(**b))
    for kind, (model, _, editable) in KINDS.items():
        api(f"/api/runs/{{id:int}}/{kind}", "POST")(lambda r, b, k=kind, m=model: studio.create(pid(r), k, m(**b)))
        if editable:
            api(f"/api/{kind}/{{id:int}}", "PATCH")(lambda r, b, k=kind: studio.update(k, pid(r), b))

    api("/api/costs")(lambda r, b: report.ledger(r.query_params["month"]))
    api("/api/costs.csv")(lambda r, b: download(report.ledger_csv(int(r.query_params["year"])), f"비용명세서-{int(r.query_params['year'])}.csv"))
    api("/api/fixed-costs", "POST")(lambda r, b: studio.save_fixed(core.FixedCost(**b)))
    api("/api/fixed-costs/{id:int}", "PUT")(lambda r, b: studio.save_fixed(core.FixedCost(**b), pid(r)))
    api("/api/fixed-costs/{id:int}", "DELETE")(lambda r, b: studio.delete_fixed(pid(r)))
    api("/api/costs", "POST")(lambda r, b: studio.common_cost(core.Cost(**b)))
    # 시간
    api("/api/time/start", "POST")(lambda r, b: studio.start_timer(b.get("run_id"), b["category"], b.get("note", "")))
    api("/api/time/stop", "POST")(lambda r, b: studio.stop_timer())
    api("/api/time", "POST")(lambda r, b: studio.save_time(core.TimeEntry(**b)))
    api("/api/time/{id:int}", "PATCH")(lambda r, b: studio.save_time(core.TimeEntry(**b), pid(r)))

    # 모의 외주. 가상 고객 모듈은 이 경로와 시나리오 실행에서만 불러온다
    @api("/api/scenarios")
    def scenarios(r, b):
        with studio.tx() as cur:
            if not studio.settings(cur)["simulation_enabled"]:
                raise StoreError("FORBIDDEN", "모의 외주 실험이 꺼져 있습니다.")
        from . import sim
        return sim.public()
    api("/api/runs/{id:int}/messages", "POST")(lambda r, b: studio.message(pid(r), **b))
    api("/api/runs/{id:int}/advance", "POST")(lambda r, b: studio.advance(pid(r), int(b["from_day"]), int(b["from_event"])))
    api("/api/runs/{id:int}/evaluate", "POST")(lambda r, b: studio.evaluate(pid(r)))
    api("/api/runs/{id:int}/solution", "POST")(lambda r, b: studio.solution(pid(r), bool(b.get("confirm"))))
    api("/api/runs/{id:int}/files/{name}")(lambda r, b: download(studio.data_file(pid(r), r.path_params["name"]), r.path_params["name"]))

    # 휴대폰 연결. 이 컴퓨터의 화면에서만 번호를 만들고 끊는다
    def local(fn):
        def run(r, b):
            if not remote_host or not is_local(r):
                raise StoreError("FORBIDDEN", "휴대폰 접속을 켠 PC의 Studio 화면에서만 할 수 있습니다.")
            return fn()
        return run
    api("/api/phone/code", "POST")(local(phones.issue))
    api("/api/phone/reset", "POST")(local(phones.reset))

    # 설정
    api("/api/settings", "PATCH")(lambda r, b: studio.patch_settings(core.SettingsPatch(**b)))
    api("/api/availability", "PUT")(lambda r, b: studio.set_availability([core.Block(**x) for x in b["blocks"]]))
    api("/api/demo", "POST")(lambda r, b: demo.load(studio))
    api("/api/demo", "DELETE")(lambda r, b: demo.clear(studio) or {"ok": True})

    @api("/api/backup")
    def export(r, b):
        return Response(json.dumps(backup.export(studio), ensure_ascii=False).encode(), media_type="application/json",
                        headers={"content-disposition": f'attachment; filename="navv6-studio-{date.today()}.json"'})
    api("/api/restore/preview", "POST")(lambda r, b: backup.preview(studio, b))
    api("/api/restore", "POST")(lambda r, b: backup.restore(studio, b))

    root = files("thinklayer").joinpath("web")

    async def page(req: Request) -> Response:
        path = req.path_params["path"]
        if path.startswith("api/"):
            return error("NOT_FOUND", "없는 주소입니다.", 404)
        target = (root / path).resolve() if path else root / "index.html"
        if path and target.is_relative_to(root) and target.is_file():
            return FileResponse(target)
        if (root / "index.html").is_file():
            return FileResponse(root / "index.html", headers={"cache-control": "no-cache"})
        return PlainTextResponse("화면이 아직 빌드되지 않았습니다. studio/ 폴더에서 'npm ci && npm run build'를 실행하세요.", 503)
    routes.append(Route("/{path:path}", page))

    @asynccontextmanager
    async def lifespan(_):
        stop = collector.start()
        yield
        stop()
    app = Starlette(routes=routes, lifespan=lifespan)
    app.add_middleware(Guard, key=key, remote_host=remote_host, phones=phones)
    return app


def serve(url: str, workspace: str, actor: str, port: int, remote_host: str | None = None) -> None:
    import uvicorn
    studio = Studio(url, workspace, actor)
    studio.ensure_workspace()
    key = os.environ.get("THINKLAYER_STUDIO_KEY") or secrets.token_urlsafe(24)
    print(f"NAVV6 Studio: http://127.0.0.1:{port}/open?key={key}", flush=True)
    uvicorn.run(create_app(studio, key, remote_host), host="127.0.0.1", port=port, log_level="warning")
