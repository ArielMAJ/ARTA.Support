"""Tests need Postgres and use its `support_test` database: `make test-database check`.
Jira and ARTA.Notifications are played by the fake here."""

import json
import os
from datetime import UTC, datetime, timedelta

os.environ |= {
    "POSTGRES_DATABASE": os.getenv("POSTGRES_TEST_DATABASE", "support_test"),
    "DATABASE_URL": "",
    "JIRA_URL": "http://jira",
    "JIRA_SITE": "https://example.atlassian.net",
    "JIRA_EMAIL": "team@example.com",
    "JIRA_API_TOKEN": "t",
    "NOTIFICATIONS_URL": "http://notifications",
    "NOTIFICATIONS_API_KEY": "k",
}

import httpx
import pytest
from sqlalchemy import text

from src.app import get_app
from src.config.env import Config
from src.config.projects import Project, hash_key
from src.database.engine import engine
from src.services import jira, mail

CATEGORIES = {"To Do": "new", "In Progress": "indeterminate", "Done": "done"}


def written(words: str) -> dict:
    """As Jira keeps what someone types."""
    lines = [
        {"type": "paragraph", "content": [{"type": "text", "text": line}]}
        for line in words.split("\n")
    ]
    return {"type": "doc", "version": 1, "content": lines}


class Outside:
    def __init__(self) -> None:
        self.issues: dict[str, dict] = {}
        self.emails: list[dict] = []
        self.asked: list[str] = []
        self.broken: set[str] = set()
        """Parts of the addresses that don't work now"""
        self.time = 0

    def touch(self, key: str) -> None:
        self.time += 1
        # Each one after the one before, also in the same instant
        when = datetime.now(UTC) + timedelta(milliseconds=self.time)
        self.issues[key]["updated"] = when.strftime("%Y-%m-%dT%H:%M:%S.%f+0000")

    def move(self, key: str, status: str) -> None:
        self.issues[key]["status"] = status
        self.touch(key)

    def comment(self, key: str, words: str, **more: object) -> dict:
        self.touch(key)
        one = {"id": str(len(self.issues[key]["comments"]) + 1), "body": written(words)}
        one |= {"created": self.issues[key]["updated"], **more}
        self.issues[key]["comments"].append(one)
        return one

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/rest/api/3")
        self.asked.append(f"{request.method} {path}")
        if any(part in f"{request.url.host}{path}" for part in self.broken):
            return httpx.Response(500)
        if request.url.host == "notifications":
            self.emails.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "sent"})
        return self._jira(request, path)

    def _jira(self, request: httpx.Request, path: str) -> httpx.Response:
        if path.endswith("/attachments"):
            assert request.headers["x-atlassian-token"] == "no-check"
            self.issues[path.split("/")[2]]["files"].append(request.content)
            return httpx.Response(200, json=[])
        body = json.loads(request.content) if request.content else {}
        if path == "/issue":
            key = f"SUP-{len(self.issues) + 1}"
            self.issues[key] = {**body["fields"], "status": "To Do", "comments": []}
            self.issues[key] |= {"files": []}
            self.touch(key)
            return httpx.Response(201, json={"key": key})
        if path == "/search/jql":
            keys = body["jql"].removeprefix("key in (").removesuffix(")").split(", ")
            found = [
                {
                    "key": key,
                    "fields": {
                        "updated": self.issues[key]["updated"],
                        "status": self._status(self.issues[key]["status"]),
                    },
                }
                for key in keys
                if key in self.issues
            ]
            return httpx.Response(200, json={"issues": found})
        key, what = path.split("/")[2:4]
        if what == "transitions":
            if request.method == "POST":
                self.move(key, list(CATEGORIES)[int(body["transition"]["id"])])
                return httpx.Response(204)
            found = [
                {"id": str(index), "to": self._status(name)}
                for index, name in enumerate(CATEGORIES)
            ]
            return httpx.Response(200, json={"transitions": found})
        if request.method == "POST":
            self.comment(key, "")["body"] = body["body"]
            return httpx.Response(201, json={})
        return httpx.Response(200, json={"comments": self.issues[key]["comments"]})

    def _status(self, name: str) -> dict:
        return {"name": name, "statusCategory": {"key": CATEGORIES[name]}}


@pytest.fixture
def outside(monkeypatch) -> Outside:
    fake = Outside()
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.answer))
    monkeypatch.setattr(jira, "_client", client)
    monkeypatch.setattr(mail, "_client", client)
    return fake


@pytest.fixture(scope="session", autouse=True)
async def database():
    yield
    await engine.dispose()


@pytest.fixture
async def client(outside, monkeypatch):
    async with engine.begin() as db:
        await db.execute(text("TRUNCATE tickets, files CASCADE"))
    # The key of each one is its id
    projects = [
        Project(id=one, name=one.title(), keys_sha256=[hash_key(one)])
        for one in ("gestao", "other")
    ]
    monkeypatch.setattr(Config, "PROJECTS", projects)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(get_app(), raise_app_exceptions=False),
        base_url="http://test",
        headers={"API-KEY": "gestao"},
    ) as client:
        yield client
