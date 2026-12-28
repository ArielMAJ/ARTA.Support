from uuid import uuid4

import pytest
from sqlalchemy import text

from src.config.env import Config
from src.config.projects import read_projects
from src.database.engine import engine
from src.services import jira

ANA = {"owner": "company-1", "person": "7"}
NEW = {
    **ANA,
    "title": "Serviço com fotos não é salvo",
    "text": "Fica carregando.\nE não salva.",
    "name": "Ana Souza",
    "email": "ana@example.com",
    "rows": [["Navegador", "Chrome no iPhone"], ["Vazio", ""]],
    "logs": [{"title": "Requisições", "text": "POST /services 500"}],
}
PHOTO = b"\xff\xd8\xff" + b"0" * 100
SOUND = b"RIFF0000WAVE" + b"0" * 100


async def opened(client, **changes):
    ticket_id = str(uuid4())
    made = await client.put(f"/tickets/{ticket_id}", json={**NEW, **changes})
    assert made.status_code == 200, made.text
    return made.json()


async def later():
    """More than what is remembered of the last time."""
    async with engine.begin() as db:
        await db.execute(text("UPDATE tickets SET checked_at = '2026-01-01'"))


async def look(client, ticket, **whose):
    await later()
    return await client.get(f"/tickets/{ticket['id']}", params={**ANA, **whose})


async def send(client, *found, **whose):
    parts = [("files", ("a", data)) for data in found]
    return await client.post("/files", data={**ANA, **whose}, files=parts)


async def test_goes_to_jira_and_to_the_email(client, outside):
    ticket = await opened(client)
    assert (ticket["status"], ticket["has_news"], ticket["is_closed"]) == (
        "open",
        False,
        False,
    )
    [message] = ticket["messages"]
    assert (message["author"], message["text"]) == ("person", NEW["text"])
    issue = outside.issues["SUP-1"]
    assert (issue["project"], issue["labels"]) == ({"key": "SUP"}, ["gestao"])
    about = jira.plain(issue["description"])
    for said in ("E não salva.", "Ana Souza", "company-1", "Chrome no iPhone", "500"):
        assert said in about
    assert "Vazio" not in about
    [email] = outside.emails
    assert "to" not in email
    assert email["subject"] == "Novo chamado em Gestao: Serviço com fotos não é salvo"
    assert email["link"] == "https://example.atlassian.net/browse/SUP-1"
    # What was only for the team isn't kept here
    async with engine.begin() as db:
        assert await db.scalar(text("SELECT details FROM tickets")) is None


async def test_the_same_one_is_not_opened_twice(client, outside):
    ticket = await opened(client)
    again = await client.put(f"/tickets/{ticket['id']}", json=NEW)
    assert again.json()["id"] == ticket["id"]
    assert (len(outside.issues), len(outside.emails)) == (1, 1)
    # And with the same id nobody reads the one of someone else
    other = await client.put(f"/tickets/{ticket['id']}", json={**NEW, "person": "8"})
    assert other.status_code == 404


async def test_only_what_is_for_the_person_leaves_jira(client, outside):
    ticket = await opened(client)
    outside.comment("SUP-1", "Isso é um bug feio do nosso lado")
    outside.comment("SUP-1", "O /cliente vai reclamar")
    outside.comment("SUP-1", "/clientes são muitos")
    hidden = {"type": "role", "value": "Admins"}
    outside.comment("SUP-1", "/cliente só para alguns", visibility=hidden)
    outside.comment("SUP-1", "/cliente Já estamos corrigindo.\nObrigado!")
    outside.move("SUP-1", "In Progress")
    seen = (await look(client, ticket)).json()
    assert seen["status"] == "working" and seen["working_at"]
    assert [(m["author"], m["text"]) for m in seen["messages"]] == [
        ("person", NEW["text"]),
        ("team", "Já estamos corrigindo.\nObrigado!"),
    ]


async def test_an_answer_can_be_corrected_or_taken_away(client, outside):
    ticket = await opened(client)
    one = outside.comment("SUP-1", "/cliente Amanha")
    assert (await look(client, ticket)).json()["answer"] == "Amanha"
    one["body"]["content"][0]["content"][0]["text"] = "/cliente Amanhã"
    outside.touch("SUP-1")
    assert (await look(client, ticket)).json()["answer"] == "Amanhã"
    outside.issues["SUP-1"]["comments"].clear()
    outside.touch("SUP-1")
    assert (await look(client, ticket)).json()["answer"] == ""


async def test_says_that_there_are_news_until_they_are_seen(client, outside):
    ticket = await opened(client)
    outside.comment("SUP-1", "/cliente Resolvido, pode testar.")
    outside.move("SUP-1", "Done")
    await later()
    [one] = (await client.get("/tickets", params=ANA)).json()
    assert (one["status"], one["has_news"], one["is_closed"]) == ("solved", True, False)
    assert one["answer"] == "Resolvido, pode testar." and one["solved_at"]
    await look(client, ticket)
    [one] = (await client.get("/tickets", params=ANA)).json()
    # Looking isn't the same as knowing that it was solved
    assert (one["has_news"], one["is_closed"]) == (False, False)
    closed = await client.post(f"/tickets/{ticket['id']}/close", json=ANA)
    assert closed.status_code == 204
    [one] = (await client.get("/tickets", params=ANA)).json()
    assert one["is_closed"]


@pytest.mark.parametrize("is_late", [False, True])
async def test_one_that_ended_takes_nothing_more(client, outside, is_late):
    ticket = await opened(client)
    path = f"/tickets/{ticket['id']}"
    outside.move("SUP-1", "Done")
    await look(client, ticket)
    said = f"{path}/messages/{uuid4()}"
    hello = {**ANA, "text": "Oi"}
    # Until then they can still talk about it
    assert (await client.put(said, json=hello)).status_code == 200
    if is_late:
        async with engine.begin() as db:
            week = "UPDATE tickets SET solved_at = solved_at - interval '7 days'"
            await db.execute(text(week))
    else:
        await client.post(f"{path}/close", json=ANA)
    assert (await look(client, ticket)).json()["is_closed"]
    for refused in (
        await client.put(f"{path}/messages/{uuid4()}", json=hello),
        await client.post(f"{path}/reopen", json=ANA),
    ):
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "TICKET_CLOSED"
    # The same one again, whose answer was lost, isn't another one
    assert (await client.put(said, json=hello)).status_code == 200
    # The team still can
    outside.move("SUP-1", "In Progress")
    assert not (await look(client, ticket)).json()["is_closed"]
    fresh = f"{path}/messages/{uuid4()}"
    assert (await client.put(fresh, json=hello)).status_code == 200


async def test_can_be_opened_again(client, outside):
    ticket = await opened(client)
    outside.move("SUP-1", "Done")
    assert (await look(client, ticket)).json()["status"] == "solved"
    again = (await client.post(f"/tickets/{ticket['id']}/reopen", json=ANA)).json()
    assert (again["status"], again["solved_at"]) == ("open", None)
    assert outside.issues["SUP-1"]["status"] == "To Do"
    said = jira.plain(outside.issues["SUP-1"]["comments"][-1]["body"])
    assert said.startswith("Mensagem do cliente:")
    # What we wrote there doesn't come back as if the team had said it
    seen = (await look(client, ticket)).json()
    assert [one["author"] for one in seen["messages"]] == ["person", "person"]
    assert len(outside.emails) == 2


async def test_messages_and_files(client, outside):
    files = (await send(client, PHOTO, SOUND)).json()
    assert [one["kind"] for one in files] == ["image", "audio"]
    ids = [one["id"] for one in files]
    ticket = await opened(client, files=ids, text="")
    assert sorted(ticket["messages"][0]["files"]) == ["audio", "image"]
    assert len(outside.issues["SUP-1"]["files"]) == 2
    path = f"/tickets/{ticket['id']}/messages/{uuid4()}"
    # Each one is used once
    said = {**ANA, "text": "Mais uma", "files": ids}
    assert (await client.put(path, json=said)).status_code == 404
    said["files"] = []
    for _ in range(2):
        sent = await client.put(path, json=said)
    assert len(sent.json()["messages"]) == 2
    assert len(outside.issues["SUP-1"]["comments"]) == 1
    async with engine.begin() as db:
        assert await db.scalar(text("SELECT count(*) FROM files")) == 0
    assert (await client.put(path, json=ANA)).status_code == 422


@pytest.mark.parametrize("broken", ["/issue", "/attachments", "notifications"])
async def test_what_failed_goes_later(client, outside, broken):
    [photo] = (await send(client, PHOTO)).json()
    outside.broken = {broken}
    ticket = await opened(client, files=[photo["id"]])
    outside.broken = set()
    await look(client, ticket)
    await look(client, ticket)
    assert len(outside.issues) == 1
    [issue] = outside.issues.values()
    assert (len(issue["files"]), len(outside.emails)) == (1, 1)
    assert "Ana Souza" in jira.plain(issue["description"])


async def test_without_jira_it_is_as_it_was(client, outside):
    ticket = await opened(client)
    outside.broken = {"jira"}
    assert (await look(client, ticket)).json()["status"] == "open"
    outside.broken = set()
    outside.move("SUP-1", "Done")
    await look(client, ticket)
    outside.broken = {"/transitions"}
    refused = await client.post(f"/tickets/{ticket['id']}/reopen", json=ANA)
    assert refused.status_code == 503
    assert (await look(client, ticket)).json()["status"] == "solved"


async def test_looking_many_times_asks_jira_once(client, outside):
    await opened(client)
    outside.asked.clear()
    for _ in range(3):
        await client.get("/tickets", params=ANA)
    assert sum("/search/jql" in one for one in outside.asked) == 1


@pytest.mark.parametrize(
    ("whose", "key"),
    [({"person": "8"}, "gestao"), ({"owner": "company-2"}, "gestao"), ({}, "other")],
)
async def test_nobody_sees_the_ones_of_others(client, whose, key):
    ticket = await opened(client)
    path, other = f"/tickets/{ticket['id']}", {**ANA, **whose}
    client.headers["API-KEY"] = key
    assert (await client.get("/tickets", params=other)).json() == []
    assert (await client.get(path, params=other)).status_code == 404
    said = {**other, "text": "x"}
    for refused in (
        await client.put(f"{path}/messages/{uuid4()}", json=said),
        await client.post(f"{path}/reopen", json=other),
        await client.post(f"{path}/close", json=other),
    ):
        assert refused.status_code == 404


async def test_nobody_uses_the_files_of_others(client):
    [photo] = (await send(client, PHOTO, person="8")).json()
    asked = await client.put(
        f"/tickets/{uuid4()}", json={**NEW, "files": [photo["id"]]}
    )
    assert asked.status_code == 404
    assert (await client.get("/tickets", params=ANA)).json() == []


@pytest.mark.parametrize("key", ["", "wrong", "x" * 300])
async def test_needs_a_key(client, key):
    client.headers["API-KEY"] = key
    refused = await client.get("/tickets", params=ANA)
    assert refused.status_code in (401, 422)
    assert (await client.get("/health")).json()["status"] == "ok"
    assert (await client.get("/ready")).status_code == 200


@pytest.mark.parametrize(
    "wrong",
    [
        {"title": ""},
        {"title": "x" * 121},
        {"text": "x" * 5001},
        {"text": "\0"},
        {"text": "\ud800"},
        {"owner": "a b"},
        {"person": "../1"},
        {"rows": [["a", "b"]] * 61},
        {"logs": [{"title": "a", "text": "x" * 20_001}]},
        {"other": 1},
    ],
)
async def test_refuses_what_is_wrong(client, outside, wrong):
    import json

    body = json.dumps({**NEW, **wrong})
    refused = await client.put(
        f"/tickets/{uuid4()}",
        content=body,
        headers={"content-type": "application/json"},
    )
    assert refused.status_code == 422
    assert not outside.issues


async def test_refuses_files_that_are_wrong(client):
    assert (await send(client, b"MZ" + b"0" * 50)).status_code == 415
    assert (await send(client, PHOTO + b"0" * 4 * 1024 * 1024)).status_code == 413
    assert (await send(client, *[PHOTO] * 5)).status_code == 422


async def test_there_is_a_limit_for_each_day(client, outside):
    for _ in range(20):
        await opened(client)
    refused = await client.put(f"/tickets/{uuid4()}", json=NEW)
    assert refused.status_code == 429
    assert (await opened(client, person="8"))["status"] == "open"


def test_the_settings_say_what_is_wrong_without_the_keys():
    key = "a" * 64
    good = f'[{{"id": "a", "name": "A", "keys_sha256": ["{key}"]}}]'
    assert read_projects(good)[0].board == "SUP"
    with pytest.raises(ValueError, match="same id"):
        read_projects(good[:-1] + "," + good[1:])
    with pytest.raises(ValueError) as error:
        read_projects('[{"id": "a", "name": "A", "keys_sha256": ["secret"]}]')
    assert "secret" not in str(error.value)


def test_the_version_is_the_same_everywhere():
    import tomllib
    from pathlib import Path

    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    assert project["version"] == Config.VERSION


async def test_the_emails_can_go_to_someone_else(client, outside, monkeypatch):
    monkeypatch.setattr(Config, "REPORTS_TO", "help@example.com")
    ticket = {"owner": "a", "person": "1", "title": "Broken", "text": "It is"}
    sent = await client.put(f"/tickets/{uuid4()}", json=ticket)
    assert sent.status_code == 200
    assert [email["to"] for email in outside.emails] == ["help@example.com"]
