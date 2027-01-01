import hashlib

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from starlette.testclient import TestClient

from thinklayer.mobile_trial import create_app, tailnet_host, trial
from thinklayer.studio.core import Studio
from thinklayer.studio.web import Phones


def test_trial_isolated_and_removed_on_error(urls):
    admin, _ = urls
    with pytest.raises(RuntimeError, match="stop trial"):
        with trial(admin) as studio:
            name = conninfo_to_dict(studio.url)["dbname"]
            assert name.startswith("tl_mobile_")
            with TestClient(create_app(studio, "trial"), base_url="http://127.0.0.1:8788") as client:
                assert client.get("/api/projects").status_code == 401
                client.get("/open?key=trial", follow_redirects=False)
                rows = client.get("/api/projects").json()
                assert [row["project_title"] for row in rows] == ["휴대폰 연동 시험"]
            raise RuntimeError("stop trial")
    with psycopg.connect(admin) as conn:
        assert not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", [name]).fetchone()


def test_only_the_named_tailnet_host_is_allowed(urls):
    host, https = "laptop.tail1234.ts.net", {"x-forwarded-proto": "https"}
    with trial(urls[0]) as studio:
        app = create_app(studio, "trial", host)
        with TestClient(app, base_url=f"https://{host}", headers=https) as phone:
            assert phone.get("/api/projects").status_code == 401
            assert phone.get("/open?key=wrong", follow_redirects=False).status_code != 303
            opened = phone.get("/open?key=trial", follow_redirects=False)
            assert opened.status_code == 303 and "secure" in opened.headers["set-cookie"].lower()
            assert phone.get("/api/projects").status_code == 200
            assert phone.get("/api/projects", headers={"origin": f"https://{host}"}).status_code == 200
            for bad in ({"host": "other.tail1234.ts.net"}, {"host": f"{host}.evil.example"}, {"origin": "https://evil.example"}):
                assert phone.get("/api/projects", headers=bad).status_code == 403
        # 주소를 지정하지 않은 서버(실제 Studio 포함)는 계속 이 컴퓨터에서만 열린다
        with TestClient(create_app(studio, "trial"), base_url=f"https://{host}", headers=https) as phone:
            assert phone.get("/open?key=trial", follow_redirects=False).status_code == 403


def test_tailnet_host_format():
    assert tailnet_host("https://Laptop.tail1234.ts.net/") == "laptop.tail1234.ts.net"
    for bad in ("evil.example", "a.b.ts.net.evil.example", "*.tail1234.ts.net", "ts.net", "100.64.0.1"):
        with pytest.raises(ValueError):
            tailnet_host(bad)


def test_phone_connects_with_a_one_time_code_from_the_pc(urls):
    host, https = "laptop.tail1234.ts.net", {"x-forwarded-proto": "https"}
    with trial(urls[0]) as studio:
        app = create_app(studio, "trial", host)
        pc = TestClient(app, base_url="http://127.0.0.1:8788", cookies={"studio_8788": "trial"})
        phone = TestClient(app, base_url=f"https://{host}", headers=https)
        stranger = TestClient(app, base_url="http://127.0.0.1:8788")
        assert pc.get("/api/session").json()["phone_url"] == f"https://{host}"
        assert stranger.post("/api/phone/code", json={}).status_code == 401
        assert phone.post("/api/phone/open", json={"code": ""}).status_code == 401
        code = pc.post("/api/phone/code", json={}).json()["code"]
        assert len(code) == 8
        assert phone.post("/api/phone/open", json={"code": "x" * 500}).status_code == 401
        opened = phone.post("/api/phone/open", json={"code": f"{code[:4]} {code[4:]}"})
        assert opened.status_code == 200 and "trial" not in opened.headers["set-cookie"] and "secure" in opened.headers["set-cookie"].lower()
        assert phone.get("/api/projects").status_code == 200
        # 휴대폰은 다른 기기를 더 연결하거나 끊지 못하고, 번호는 다시 쓸 수 없다
        assert phone.get("/api/session").json()["phone_url"] is None
        assert phone.post("/api/phone/code", json={}).status_code == 403
        assert TestClient(app, base_url=f"https://{host}", headers=https).post("/api/phone/open", json={"code": code}).status_code == 401
        # Studio를 다시 켜도(접속 키가 바뀌어도) 휴대폰은 그대로 쓰고, 끊으면 어느 쪽에서도 못 쓴다
        again = create_app(studio, "new-key", host)
        kept = TestClient(again, base_url=f"https://{host}", headers=https, cookies=dict(phone.cookies))
        assert kept.get("/api/projects").status_code == 200
        assert TestClient(again, base_url="http://127.0.0.1:8788", cookies={"studio_8788": "trial"}).get("/api/projects").status_code == 401
        assert pc.post("/api/phone/reset", json={}).json() == {"disconnected": 1}
        assert kept.get("/api/projects").status_code == 401
        assert phone.get("/api/projects").status_code == 401
        assert pc.get("/api/projects").status_code == 200
        # 주소를 정하지 않은 Studio에서는 번호를 만들 수 없다
        plain = TestClient(create_app(studio, "trial"), base_url="http://127.0.0.1:8788", cookies={"studio_8788": "trial"})
        assert plain.post("/api/phone/code", json={}).status_code == 403


def test_remembered_phone_is_hashed_hidden_from_agents_and_expires(urls):
    owner, agent = urls
    studio, other = Studio(owner, "phones-a", "owner"), Studio(owner, "phones-b", "owner")
    studio.ensure_workspace()
    other.ensure_workspace()
    p = Phones(studio)
    token = p.redeem(p.issue()["code"])
    assert p.known(token) and not p.known("wrong") and not p.known(None)
    assert not Phones(other).known(token) and Phones(other).reset() == {"disconnected": 0}
    with psycopg.connect(owner) as conn:
        digest = conn.execute("SELECT token_hash FROM studio.phones").fetchone()[0]
        assert digest == hashlib.sha256(token.encode()).digest()
        assert not p.known(digest.hex())
    with psycopg.connect(agent, autocommit=True) as conn:
        for q in ("SELECT * FROM studio.phones", "DELETE FROM studio.phones",
                  "INSERT INTO studio.phones (workspace_id, token_hash) VALUES (1, sha256('x'))"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(q)
    with psycopg.connect(owner) as conn:  # 실수로 권한을 줘도 보거나 넣지 못한다
        conn.execute("GRANT USAGE ON SCHEMA studio TO thinklayer_agent; GRANT SELECT, INSERT ON studio.phones TO thinklayer_agent")
        conn.execute("SET ROLE thinklayer_agent")
        assert conn.execute("SELECT count(*) FROM studio.phones").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO studio.phones (workspace_id, token_hash) VALUES (1, sha256('x'))")
        conn.rollback()
    def seen(days):
        with psycopg.connect(owner) as conn:
            conn.execute("UPDATE studio.phones SET seen_at = now() - make_interval(days => %s)", [days])
    seen(29)
    assert p.known(token)
    with psycopg.connect(owner) as conn:  # 쓰면 기간이 다시 늘어난다
        assert conn.execute("SELECT seen_at > now() - interval '1 minute' FROM studio.phones").fetchone()[0]
    seen(31)
    assert not p.known(token)


def test_phone_code_expires_and_limits_guesses(urls, monkeypatch):
    studio = Studio(urls[0], "phones-code", "owner")
    studio.ensure_workspace()
    now = [100.0]
    monkeypatch.setattr("thinklayer.studio.web.time.monotonic", lambda: now[0])
    p = Phones(studio)
    code = p.issue()["code"]
    for _ in range(Phones.TRIES):
        assert p.redeem("wrong") is None
    assert p.redeem(code) is None
    code = p.issue()["code"]
    now[0] += Phones.LIFE + 1
    assert p.redeem(code) is None
    assert p.redeem(p.issue()["code"])
