"""PC와 휴대폰에서 함께 쓰는 일회용 가상 프로젝트."""

import argparse
import os
import secrets
import socket
from contextlib import contextmanager

import psycopg
import uvicorn
from psycopg import sql
from psycopg.conninfo import make_conninfo

from . import db
from .studio.core import NewProject, Studio
from .studio.web import create_app, tailnet_host


@contextmanager
def trial(admin):
    name = "tl_mobile_" + secrets.token_hex(10)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            owner = make_conninfo(admin, dbname=name)
            db.migrate(owner)
            studio = Studio(owner, "mobile-trial", "human")
            studio.ensure_workspace()
            studio.create_project(NewProject(title="휴대폰 연동 시험", goal="가상 작업을 두 화면에서 확인"))
            yield studio
        finally:
            conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def _host(value: str) -> str:
    try:
        return tailnet_host(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def main():
    parser = argparse.ArgumentParser(description="PC와 휴대폰에서 함께 쓰는 일회용 가상 프로젝트")
    parser.add_argument("--tailscale-host", type=_host, help="휴대폰에서 열 이 컴퓨터의 Tailscale 주소")
    remote = parser.parse_args().tailscale_host
    admin = os.getenv("THINKLAYER_TEST_URL")
    if not admin:
        raise SystemExit("시험용 PostgreSQL 접속 주소 THINKLAYER_TEST_URL을 지정하세요.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8788))
        with trial(admin) as studio:
            key = secrets.token_urlsafe(24)
            print("가상 자료 전용 · Ctrl+C로 종료하면 시험 DB가 삭제됩니다.")
            print(f"http://127.0.0.1:8788/open?key={key}", flush=True)
            if remote:
                print(f"휴대폰: https://{remote}/open?key={key}", flush=True)
            config = uvicorn.Config(create_app(studio, key, remote), log_level="warning", access_log=False)
            uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
