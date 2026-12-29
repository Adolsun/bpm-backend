import asyncio
import json
from contextlib import ExitStack
from typing import Any, Callable, Dict, Optional, Tuple
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.dialects.mysql import MEDIUMINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine


@compiles(MEDIUMINT, "sqlite")
def compile_mediumint_for_sqlite(type_, compiler, **kw):
    return "INTEGER"


def create_test_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SQLModel.metadata.create_all(engine)
    return engine


def call_api(
    app: Any,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, Any]]:
    body = (
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if payload is not None
        else b""
    )
    headers = [
        (b"host", b"testserver"),
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "state": {},
    }
    incoming = [{"type": "http.request", "body": body, "more_body": False}]
    messages = []

    async def receive():
        if incoming:
            return incoming.pop(0)
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    try:
        asyncio.run(app(scope, receive, send))
    except Exception:
        # Starlette 的 ServerErrorMiddleware 发出 500 响应后仍会重抛给 ASGI 服务器。
        if not messages or "status" not in messages[0]:
            raise
    status_code = messages[0]["status"]
    response_body = b"".join(
        message.get("body", b"") for message in messages[1:]
    )
    return status_code, json.loads(response_body.decode("utf-8"))


class patch_bilibili:
    """Patch the Bilibili fetch regardless of whether it was imported by value."""

    def __init__(self, fetch: Callable[[str], Any]):
        self.fetch = fetch
        self.stack = ExitStack()

    def __enter__(self):
        for target in (
            "utils.bilibiliApi.get_collection_data_and_episodes",
            "services.collection_service.get_collection_data_and_episodes",
            "apis.collection_video.router.get_collection_data_and_episodes",
        ):
            self.stack.enter_context(
                patch(target, side_effect=self.fetch, create=True)
            )
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self.stack.__exit__(exc_type, exc_value, traceback)


def make_collection(
    season_id: int,
    title: str,
    up_name: str,
    bvids: list,
    duration: int = 60,
) -> Tuple[Dict[str, Any], list]:
    episodes = [
        {
            "bvid": bvid,
            "title": f"{title}-{bvid}",
            "arc": {"duration": duration + index},
        }
        for index, bvid in enumerate(bvids)
    ]
    return (
        {
            "season_id": season_id,
            "title": title,
            "total_episodes": len(episodes),
            "up_name": up_name,
        },
        episodes,
    )
