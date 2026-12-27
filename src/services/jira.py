"""What is asked of Jira. Nothing here knows about the database."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from src.config.env import Config

_client = httpx.AsyncClient(
    # Tries again only when it couldn't connect
    transport=httpx.AsyncHTTPTransport(retries=2),
    timeout=12,
)

FOR_THE_PERSON = re.compile(r"^\s*[/@]cliente\b[\s:,.-]*", re.I)
"""How a comment of the team begins when it is for the person. The others are only for
the team, so what isn't exactly like this never leaves Jira"""

STATUS = {"new": "open", "indeterminate": "working", "done": "solved"}
"""By the category, so that a board can have the columns that it wants"""


@dataclass(frozen=True)
class Comment:
    id: str
    text: str
    created_at: datetime


@dataclass(frozen=True)
class State:
    status: str
    updated: str


def is_on() -> bool:
    return bool(Config.JIRA_URL and Config.JIRA_EMAIL and Config.JIRA_API_TOKEN)


async def _ask(method: str, path: str, **more: Any) -> Any:
    response = await _client.request(
        method,
        f"{Config.JIRA_URL}/rest/api/3{path}",
        auth=(Config.JIRA_EMAIL, Config.JIRA_API_TOKEN),
        **more,
    )
    response.raise_for_status()
    return response.json() if response.content else None


# What is written there


def _words(text: str) -> list[dict]:
    parts: list[dict] = []
    for index, line in enumerate(text.splitlines()):
        if index:
            parts.append({"type": "hardBreak"})
        if line:
            parts.append({"type": "text", "text": line})
    return parts


def paragraph(text: str) -> dict:
    return {"type": "paragraph", "content": _words(text)}


def heading(text: str) -> dict:
    return {
        "type": "heading",
        "attrs": {"level": 3},
        "content": [{"type": "text", "text": text}],
    }


def rows(pairs: list[tuple[str, str]]) -> dict:
    return {
        "type": "bulletList",
        "content": [
            {
                "type": "listItem",
                "content": [
                    {
                        "type": "paragraph",
                        "content": [
                            {
                                "type": "text",
                                "text": f"{name}: ",
                                "marks": [{"type": "strong"}],
                            },
                            {"type": "text", "text": value},
                        ],
                    }
                ],
            }
            for name, value in pairs
            if value
        ],
    }


def log(title: str, text: str) -> dict:
    """Closed until someone opens it."""
    return {
        "type": "expand",
        "attrs": {"title": title},
        "content": [{"type": "codeBlock", "content": [{"type": "text", "text": text}]}],
    }


def _document(blocks: list[dict]) -> dict:
    # Jira refuses empty lists and empty blocks
    full = [one for one in blocks if one["type"] == "paragraph" or one.get("content")]
    return {"type": "doc", "version": 1, "content": full}


async def create(board: str, title: str, blocks: list[dict], labels: list[str]) -> str:
    fields = {
        "project": {"key": board},
        "issuetype": {"name": Config.JIRA_KIND},
        "summary": " ".join(title.split()),
        "description": _document(blocks),
        "labels": labels,
    }
    return (await _ask("POST", "/issue", json={"fields": fields}))["key"]


async def attach(key: str, name: str, mime: str, data: bytes) -> None:
    await _ask(
        "POST",
        f"/issue/{key}/attachments",
        files={"file": (name, data, mime)},
        headers={"X-Atlassian-Token": "no-check"},
    )


async def comment(key: str, blocks: list[dict]) -> None:
    await _ask("POST", f"/issue/{key}/comment", json={"body": _document(blocks)})


async def reopen(key: str) -> None:
    """To the first column that isn't the end."""
    found = (await _ask("GET", f"/issue/{key}/transitions"))["transitions"]
    kind = {
        one["id"]: STATUS.get(one["to"]["statusCategory"]["key"], "") for one in found
    }
    for wanted in ("open", "working"):
        for transition, status in kind.items():
            if status == wanted:
                body = {"transition": {"id": transition}}
                await _ask("POST", f"/issue/{key}/transitions", json=body)
                return


# What is read there


async def states(keys: list[str]) -> dict[str, State]:
    """The ones that were deleted there aren't in the answer."""
    # A key is letters, a hyphen and numbers, and it came from Jira itself
    body = {
        "jql": f"key in ({', '.join(keys)})",
        "fields": ["status", "updated"],
        "maxResults": len(keys),
    }
    found = await _ask("POST", "/search/jql", json=body)
    return {
        one["key"]: State(
            STATUS.get(one["fields"]["status"]["statusCategory"]["key"], "open"),
            one["fields"]["updated"],
        )
        for one in found["issues"]
    }


async def answers(key: str) -> list[Comment]:
    """Only the comments that the team wrote for the person."""
    path = f"/issue/{key}/comment"
    found = await _ask("GET", path, params={"maxResults": 200, "orderBy": "-created"})
    read = []
    for one in found["comments"]:
        text = plain(one["body"])
        # One that only some can see in Jira is never for the person
        if one.get("visibility") or not FOR_THE_PERSON.match(text):
            continue
        if said := FOR_THE_PERSON.sub("", text, count=1).strip():
            when = datetime.fromisoformat(one["created"])
            read.append(Comment(str(one["id"]), said, when))
    return read


_BLOCKS = {"paragraph", "heading", "listItem", "codeBlock", "blockquote", "rule"}


def plain(node: dict) -> str:
    """The words of a document of Jira, one line for each paragraph."""

    def walk(one: dict) -> str:
        kind = one.get("type")
        if kind == "text":
            return one.get("text", "")
        if kind == "hardBreak":
            return "\n"
        if kind in ("mention", "emoji"):
            return one.get("attrs", {}).get("text", "")
        if kind == "inlineCard":
            return one.get("attrs", {}).get("url", "")
        inside = "".join(walk(part) for part in one.get("content", []))
        if kind == "listItem":
            return f"- {inside.strip()}\n"
        return f"{inside}\n" if kind in _BLOCKS else inside

    return re.sub(r"\n{3,}", "\n\n", walk(node)).strip()
