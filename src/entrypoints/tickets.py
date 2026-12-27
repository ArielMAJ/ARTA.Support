from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Header, Query, UploadFile
from fastapi import File as Upload

from src.config.env import Config
from src.config.projects import Project, find_project
from src.exceptions.errors import WrongKey
from src.schemas.tickets import (
    FileOut,
    Id,
    MessageIn,
    TicketIn,
    TicketOut,
    WholeTicket,
    Whose,
)
from src.services import files, tickets

router = APIRouter(tags=["Tickets"])


async def _project(api_key: Annotated[str, Header(max_length=200)] = "") -> Project:
    project = find_project(Config.PROJECTS, api_key)
    if not project:
        raise WrongKey()
    return project


Calling = Annotated[Project, Depends(_project)]


async def _whose(
    owner: Annotated[Id, Query()], person: Annotated[Id, Query()]
) -> Whose:
    return Whose(owner=owner, person=person)


Asking = Annotated[Whose, Depends(_whose)]


@router.post("/files", status_code=201)
async def send_files(
    project: Calling,
    owner: Annotated[Id, Form()],
    person: Annotated[Id, Form()],
    found: Annotated[list[UploadFile], Upload(alias="files", max_length=4)],
) -> list[FileOut]:
    """Before the ticket or the message that uses them, which can still be waiting for
    the person to agree. After two days without one, they are deleted."""
    read = [await one.read(files.MAX_BYTES + 1) for one in found]
    return await files.keep(project, Whose(owner=owner, person=person), read)


@router.get("/tickets")
async def list_tickets(project: Calling, whose: Asking) -> list[TicketOut]:
    return await tickets.of_person(project, whose)


@router.put("/tickets/{ticket_id}")
async def open_ticket(project: Calling, ticket_id: UUID, new: TicketIn) -> WholeTicket:
    """The project chooses the id, so that repeating it doesn't open another one."""
    return await tickets.open_one(project, ticket_id, new)


@router.get("/tickets/{ticket_id}")
async def read_ticket(project: Calling, whose: Asking, ticket_id: UUID) -> WholeTicket:
    """After it, there are no news."""
    return await tickets.read(project, whose, ticket_id)


@router.put("/tickets/{ticket_id}/messages/{message_id}")
async def say(
    project: Calling, ticket_id: UUID, message_id: UUID, new: MessageIn
) -> WholeTicket:
    return await tickets.say(project, ticket_id, message_id, new)


@router.post("/tickets/{ticket_id}/reopen")
async def reopen(project: Calling, ticket_id: UUID, whose: Whose) -> WholeTicket:
    return await tickets.reopen(project, whose, ticket_id)


@router.post("/tickets/{ticket_id}/close", status_code=204)
async def close(project: Calling, ticket_id: UUID, whose: Whose) -> None:
    """The person was told that it was solved."""
    await tickets.close(project, whose, ticket_id)
