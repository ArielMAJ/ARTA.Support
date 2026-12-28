"""
The tickets of the people of a project. Each one is kept here first and then taken to
Jira, so that nothing is lost when Jira doesn't answer: the next time that someone looks
at it, what is missing is sent.

The news come from Jira when the person looks. Nothing has to be configured there for
it, and there is no address here that Jira, or anyone who pretends to be it, can call.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from loguru import logger
from sqlalchemy import delete, func, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.projects import Project
from src.database.engine import session
from src.database.models import File, Message, Ticket
from src.exceptions.errors import ApiError, Closed, NotFound, TooMany
from src.schemas.tickets import (
    MessageIn,
    MessageOut,
    TicketIn,
    TicketOut,
    WholeTicket,
    Whose,
)
from src.services import files, jira, mail

CHECK_AGAIN = timedelta(seconds=20)
MOST_SHOWN = 100
TIME_TO_ANSWER = timedelta(days=7)
"""To say if what was solved works"""
IN_A_DAY = {Ticket: 20, Message: 100}


def _mine(project: Project, whose: Whose):
    return (
        Ticket.project == project.id,
        Ticket.owner == whose.owner,
        Ticket.person == whose.person,
    )


async def _find(
    db: AsyncSession, project: Project, whose: Whose, ticket_id: UUID, **more: bool
) -> Ticket:
    found = await db.scalar(
        select(Ticket)
        .where(Ticket.id == ticket_id, *_mine(project, whose))
        .with_for_update(**more)
    )
    if not found:
        raise NotFound()
    return found


async def _require_room(
    db: AsyncSession, project: Project, whose: Whose, what: type[Ticket | Message]
) -> None:
    since = datetime.now(UTC) - timedelta(days=1)
    asked = select(func.count()).where(*_mine(project, whose), what.created_at > since)
    if what is Message:
        asked = asked.where(
            Message.ticket_id == Ticket.id, Message.author == "person"
        ).select_from(Message, Ticket)
    if (await db.scalar(asked) or 0) >= IN_A_DAY[what]:
        raise TooMany()


# What the person does


async def open_one(project: Project, ticket_id: UUID, new: TicketIn) -> WholeTicket:
    async with session() as db:
        known = await db.get(Ticket, ticket_id)
        if not known:
            await _require_room(db, project, new, Ticket)
            details = new.model_dump(include={"name", "email", "rows", "logs"})
            made = await db.scalar(
                insert(Ticket)
                .values(
                    id=ticket_id,
                    project=project.id,
                    owner=new.owner,
                    person=new.person,
                    title=new.title,
                    status="open",
                    details=details,
                    jira_updated="",
                )
                .on_conflict_do_nothing()
                .returning(Ticket.id)
            )
            if made:
                await _say(db, project, ticket_id, ticket_id, new)
    await _deliver(project, ticket_id)
    return await read(project, new, ticket_id, checks=False)


async def _say(
    db: AsyncSession, project: Project, ticket_id: UUID, own: UUID, new: MessageIn
) -> None:
    message = Message(id=own, ticket_id=ticket_id, author="person", text=new.text)
    db.add(message)
    await db.flush()
    await files.use(db, project, new, message, new.files)


async def say(
    project: Project, ticket_id: UUID, message_id: UUID, new: MessageIn
) -> WholeTicket:
    async with session() as db:
        ticket = await _find(db, project, new, ticket_id)
        known = await db.get(Message, message_id)
        if known and known.ticket_id != ticket.id:
            raise NotFound()
        if not known:
            if _is_closed(ticket):
                raise Closed()
            await _require_room(db, project, new, Message)
            await _say(db, project, ticket.id, message_id, new)
    await _deliver(project, ticket_id)
    return await read(project, new, ticket_id)


async def reopen(project: Project, whose: Whose, ticket_id: UUID) -> WholeTicket:
    """It was solved, and it isn't."""
    async with session() as db:
        ticket = await _find(db, project, whose, ticket_id)
        if _is_closed(ticket):
            raise Closed()
        if ticket.status == "solved":
            if ticket.jira_key:
                try:
                    await jira.reopen(ticket.jira_key)
                except httpx.HTTPError as error:
                    _failed(error)
                    raise ApiError(code="UNAVAILABLE", status=503) from None
            ticket.status, ticket.jira_updated = "open", ""
            ticket.solved_at = ticket.closed_at = ticket.working_at = None
            again = "O problema continua. O chamado foi reaberto."
            db.add(Message(ticket_id=ticket.id, author="person", text=again))
    await _deliver(project, ticket_id)
    return await read(project, whose, ticket_id, checks=False)


async def close(project: Project, whose: Whose, ticket_id: UUID) -> None:
    """They know that it was solved."""
    async with session() as db:
        ticket = await _find(db, project, whose, ticket_id)
        if ticket.status == "solved" and not ticket.closed_at:
            ticket.closed_at = ticket.seen_at = datetime.now(UTC)


# What the person sees


async def read(
    project: Project, whose: Whose, ticket_id: UUID, checks: bool = True
) -> WholeTicket:
    if checks:
        async with session() as db:
            ticket = await _find(db, project, whose, ticket_id, read=True)
        await _check(project, [ticket])
    async with session() as db:
        ticket = await _find(db, project, whose, ticket_id)
        messages = list(
            await db.scalars(
                select(Message)
                .where(Message.ticket_id == ticket_id)
                .order_by(Message.created_at, Message.id)
            )
        )
        ticket.seen_at = datetime.now(UTC)
        shown = _shown(ticket, messages)
    return WholeTicket(
        **shown.model_dump(),
        messages=[MessageOut.model_validate(one) for one in messages],
    )


async def of_person(project: Project, whose: Whose) -> list[TicketOut]:
    """The newest first."""

    async def find(db: AsyncSession) -> list[Ticket]:
        asked = select(Ticket).where(*_mine(project, whose))
        asked = asked.order_by(Ticket.created_at.desc()).limit(MOST_SHOWN)
        return list(await db.scalars(asked))

    async with session() as db:
        found = await find(db)
    await _check(project, found)
    async with session() as db:
        found = await find(db)
        said = await db.scalars(
            select(Message)
            .where(
                Message.ticket_id.in_([one.id for one in found]),
                Message.author == "team",
            )
            .order_by(Message.created_at)
        )
        last = {one.ticket_id: one for one in said}
    return [_shown(one, [last[one.id]] if one.id in last else []) for one in found]


def _is_closed(ticket: Ticket) -> bool:
    """The person said that it works, or had time to say that it doesn't. Only the team
    opens it again, in Jira."""
    if ticket.status != "solved":
        return False
    late = datetime.now(UTC) - TIME_TO_ANSWER
    return bool(ticket.closed_at or (ticket.solved_at and ticket.solved_at < late))


def _shown(ticket: Ticket, messages: list[Message]) -> TicketOut:
    said = [one.text for one in messages if one.author == "team"]
    news = ticket.team_at
    return TicketOut(
        id=ticket.id,
        title=ticket.title,
        status=ticket.status,  # type: ignore[arg-type]
        created_at=ticket.created_at,
        working_at=ticket.working_at,
        solved_at=ticket.solved_at,
        updated_at=max(filter(None, (ticket.created_at, news))),
        has_news=bool(news and news > ticket.seen_at),
        is_closed=_is_closed(ticket),
        answer=said[-1] if said else "",
    )


# To and from Jira


def _failed(error: Exception) -> None:
    # Without its text, which has the address and what was sent
    status = error.response.status_code if hasattr(error, "response") else ""
    logger.error(f"Jira failed: {type(error).__name__} {status}")


async def _deliver(project: Project, ticket_id: UUID) -> None:
    """Sends what wasn't sent yet. What works is written down at once, so that a failure
    in the middle doesn't send the same thing again."""
    if jira.is_on():
        async with session() as db:
            ticket = await db.get(Ticket, ticket_id, with_for_update=True)
            try:
                await _to_jira(db, project, ticket)
            except (httpx.HTTPError, KeyError, ValueError) as error:
                _failed(error)
    if mail.is_on():
        async with session() as db:
            ticket = await db.get(Ticket, ticket_id, with_for_update=True)
            await _to_email(db, project, ticket)
    async with session() as db:
        # Jira and the email have it now, and it isn't needed here anymore
        first = Message.emailed if mail.is_on() else true()
        done = select(Message.id).where(Message.id == ticket_id, first)
        await db.execute(
            update(Ticket)
            .where(Ticket.id == ticket_id, Ticket.jira_key.is_not(None), done.exists())
            .values(details=None)
        )


async def _waiting(db: AsyncSession, ticket: Ticket, what) -> list[Message]:
    return list(
        await db.scalars(
            select(Message)
            .where(
                Message.ticket_id == ticket.id,
                Message.author == "person",
                ~what,
            )
            .order_by(Message.created_at)
        )
    )


def _who(ticket: Ticket) -> list[tuple[str, str]]:
    known = ticket.details or {}
    return [
        ("Nome", known.get("name", "")),
        ("E-mail", known.get("email", "")),
        ("ID da pessoa", ticket.person),
        ("ID do cliente", ticket.owner),
        *((name, value) for name, value in known.get("rows", [])),
    ]


async def _to_jira(db: AsyncSession, project: Project, ticket: Ticket) -> None:
    waiting = await _waiting(db, ticket, Message.in_jira)
    if not ticket.jira_key:
        first = waiting[0]
        logs = (ticket.details or {}).get("logs", [])
        ticket.jira_key = await jira.create(
            project.board,
            ticket.title,
            [
                jira.paragraph(first.text or "(sem texto: veja os anexos)"),
                jira.heading("Quem abriu"),
                jira.rows(_who(ticket)),
                *(jira.log(one["title"], one["text"]) for one in logs if one["text"]),
            ],
            [project.id],
        )
    for message in waiting:
        # The first one is the description
        if message.id != ticket.id and message.text:
            said = [jira.paragraph(f"Mensagem do cliente:\n{message.text}")]
            await jira.comment(ticket.jira_key, said)
        message.in_jira = True
    # Also the ones of a message that already went, when only they failed
    kept = await db.scalars(
        select(File)
        .join(Message, File.message_id == Message.id)
        .where(Message.ticket_id == ticket.id)
        .order_by(File.created_at, File.id)
    )
    for one in list(kept):
        name = f"{one.id.hex[:8]}.{files.EXTENSIONS[one.mime]}"
        await jira.attach(ticket.jira_key, name, one.mime, one.data)
        await db.delete(one)


async def _to_email(db: AsyncSession, project: Project, ticket: Ticket) -> None:
    for message in await _waiting(db, ticket, Message.emailed):
        is_first = message.id == ticket.id
        what = "Novo chamado" if is_first else "Nova mensagem"
        message.emailed = await mail.report(
            project,
            key=f"ticket:{message.id}",
            subject=f"{what} em {project.name}: {ticket.title}",
            title=ticket.title,
            text=message.text or "Sem texto: veja os anexos no Jira.",
            rows=_who(ticket) if is_first else [],
            jira_key=ticket.jira_key,
        )
        if not message.emailed:
            return


async def _undelivered(ids: list[UUID]) -> list[UUID]:
    missing = ~Message.in_jira | File.id.is_not(None)
    if mail.is_on():
        missing |= ~Message.emailed
    asked = (
        select(Message.ticket_id)
        .outerjoin(File, File.message_id == Message.id)
        .where(Message.ticket_id.in_(ids), Message.author == "person", missing)
        .distinct()
    )
    async with session() as db:
        return list(await db.scalars(asked))


async def _check(project: Project, found: list[Ticket]) -> None:
    """What the team did since the last time. Without Jira, it is as it was."""
    if not jira.is_on():
        return
    old = datetime.now(UTC) - CHECK_AGAIN
    due = [one for one in found if not one.checked_at or one.checked_at < old]
    for one in await _undelivered([one.id for one in due]):
        await _deliver(project, one)
    known = {one.jira_key: one for one in due if one.jira_key}
    if not known:
        return
    try:
        states = await jira.states(list(known))
        changed = [
            key
            for key, state in states.items()
            if state.updated != known[key].jira_updated
        ]
        read = await asyncio.gather(*(jira.answers(key) for key in changed))
    except (httpx.HTTPError, KeyError, ValueError) as error:
        _failed(error)
        return
    answers = dict(zip(changed, read, strict=True))
    async with session() as db:
        now = datetime.now(UTC)
        rows = await db.scalars(
            select(Ticket)
            .where(Ticket.id.in_([one.id for one in known.values()]))
            .order_by(Ticket.id)
            .with_for_update()
        )
        for ticket in list(rows):
            ticket.checked_at = now
            if ticket.jira_key in answers:
                state = states[ticket.jira_key]
                await _write_answers(db, ticket, answers[ticket.jira_key])
                _move(ticket, state.status, now)
                ticket.jira_updated = state.updated


def _move(ticket: Ticket, status: str, now: datetime) -> None:
    if status == ticket.status:
        return
    ticket.status, ticket.team_at = status, now
    if status == "solved":
        ticket.solved_at, ticket.closed_at = now, None
        ticket.working_at = ticket.working_at or now
    else:
        ticket.solved_at = ticket.closed_at = None
        ticket.working_at = now if status == "working" else None


async def _write_answers(
    db: AsyncSession, ticket: Ticket, said: list[jira.Comment]
) -> None:
    """As they are in Jira now: one can have been corrected or taken away."""
    asked = select(Message).where(
        Message.ticket_id == ticket.id, Message.author == "team"
    )
    known = {one.comment_id: one for one in await db.scalars(asked)}
    for one in said:
        if one.id in known:
            known.pop(one.id).text = one.text
            continue
        db.add(
            Message(
                ticket_id=ticket.id,
                author="team",
                text=one.text,
                comment_id=one.id,
                in_jira=True,
                emailed=True,
                created_at=one.created_at,
            )
        )
        ticket.team_at = max(filter(None, (ticket.team_at, one.created_at)))
    gone = [one.id for one in known.values()]
    if gone:
        await db.execute(delete(Message).where(Message.id.in_(gone)))
