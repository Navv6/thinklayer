"""Studio 웹 서버. 이 컴퓨터(loopback)에서만 열고, 시작할 때 출력한 접속 링크로 연 브라우저만 받는다."""

import json
import mimetypes
import os
import re
import secrets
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
from . import backup, core, demo
from .core import KINDS, Studio, jsonable
from .report import Report

STATUS = {"NOT_FOUND": 404, "INVALID": 422, "CONFLICT": 409, "FORBIDDEN": 403, "INCOMPLETE": 409, "TOO_LARGE": 413}
LOCAL = ("127.0.0.1", "localhost", "[::1]")
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
MAX_BODY = 50_000_000
# Windows는 레지스트리에서 파일 형식을 읽어 .js가 text/plain이 될 수 있다. 그러면 브라우저가 화면을 실행하지 않는다
for _type, _ext in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("font/woff2", ".woff2")):
    mimetypes.add_type(_type, _ext)


class Guard:
    """다른 사이트가 브라우저를 통해 이 서버를 읽거나 조작하지 못하게 한다(DNS 리바인딩, CSRF).

    접속 키가 없으면 API를 막는다. 같은 컴퓨터의 에이전트가 주소만 호출해 스스로 승인하는 일을 막기 위해서다.
    """

    def __init__(self, app, key: str):
        self.app, self.key = app, key

    def _same(self, given: str | None) -> bool:
        return secrets.compare_digest((given or "").encode(), self.key.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)
        host, origin = req.headers.get("host", ""), req.headers.get("origin")
        bad = re.sub(r":\d+$", "", host) not in LOCAL or (origin is not None and urlsplit(origin).netloc != host)
        if req.method not in ("GET", "HEAD") and not req.headers.get("content-type", "").startswith("application/json"):
            bad = True
        if bad:
            return await error("FORBIDDEN", "이 컴퓨터의 Studio 화면에서만 쓸 수 있습니다.", 403)(scope, receive, send)
        # 쿠키는 포트를 구분하지 않으므로 이름에 포트를 넣는다
        cookie = f"studio_{urlsplit('//' + host).port or 80}"
        if scope["path"] == "/open" and self._same(req.query_params.get("key")):
            go = RedirectResponse("/", 303)
            go.set_cookie(cookie, self.key, max_age=60 * 60 * 24 * 30, httponly=True, samesite="strict")
            return await go(scope, receive, send)
        if scope["path"].startswith("/api/") and not self._same(req.cookies.get(cookie)):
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


def _explain(e: ValidationError) -> str:
    return " / ".join(f"{'.'.join(map(str, x['loc'])) or '입력'}: {x['msg']}" for x in e.errors()[:3])


def create_app(studio: Studio, key: str) -> Starlette:
    report, routes = Report(studio), []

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
                    return error("DB_UNAVAILABLE", "데이터베이스에 연결하지 못했습니다. 실행 중인지 확인하세요.", 503)
            routes.append(Route(path, endpoint, methods=[method]))
            return fn
        return wrap

    def pid(req: Request, name: str = "id") -> int:
        return int(req.path_params[name])

    def download(text: str, name: str) -> Response:
        return Response(text.encode(), media_type="text/csv; charset=utf-8" if name.endswith(".csv") else "application/octet-stream",
                        headers={"content-disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    # 조회
    api("/api/session")(lambda r, b: report.session())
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
    api("/api/runs/{id:int}", "PATCH")(lambda r, b: studio.patch_run(pid(r), core.RunPatch(**b)))
    api("/api/runs/{id:int}/replicate", "POST")(lambda r, b: studio.replicate(pid(r), core.Replicate(**b)))
    api("/api/runs/{id:int}/status", "POST")(lambda r, b: studio.transition(pid(r), b["to"], b.get("reason", "")))
    api("/api/runs/{id:int}/accept", "POST")(lambda r, b: studio.accept(pid(r)))
    api("/api/runs/{id:int}/hold", "POST")(lambda r, b: studio.hold(pid(r), b["kind"], bool(b["on"])))
    api("/api/runs/{id:int}/artifacts", "POST")(lambda r, b: studio.add_artifact(pid(r), core.Artifact(**b)))
    api("/api/artifacts/{id:int}")(lambda r, b: (lambda a: download(a["content"], a["name"]))(studio.artifact(pid(r))))
    api("/api/tests/{id:int}/results", "POST")(lambda r, b: studio.add_result(pid(r), core.TestResult(**b)))
    api("/api/changes/{id:int}/decision", "POST")(lambda r, b: studio.decide_change(pid(r), **b))
    api("/api/proposals/decision", "POST")(lambda r, b: studio.decide_proposal(**b))
    for kind, (model, _, editable) in KINDS.items():
        api(f"/api/runs/{{id:int}}/{kind}", "POST")(lambda r, b, k=kind, m=model: studio.create(pid(r), k, m(**b)))
        if editable:
            api(f"/api/{kind}/{{id:int}}", "PATCH")(lambda r, b, k=kind: studio.update(k, pid(r), b))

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
    app = Starlette(routes=routes)
    app.add_middleware(Guard, key=key)
    return app


def serve(url: str, workspace: str, actor: str, port: int) -> None:
    import uvicorn
    studio = Studio(url, workspace, actor)
    studio.ensure_workspace()
    key = os.environ.get("THINKLAYER_STUDIO_KEY") or secrets.token_urlsafe(24)
    print(f"NAVV6 Studio: http://127.0.0.1:{port}/open?key={key}", flush=True)
    uvicorn.run(create_app(studio, key), host="127.0.0.1", port=port, log_level="warning")
