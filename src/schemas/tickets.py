"""The limits of everything that arrives, in one place."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _clean(value: object) -> object:
    """Null characters and halves of emojis stop the database."""
    if not isinstance(value, str):
        return value
    if "\0" in value or any("\ud800" <= char <= "\udfff" for char in value):
        raise ValueError("BAD_TEXT")
    return value.strip()


def words(longest: int, shortest: int = 0) -> type[str]:
    return Annotated[  # type: ignore[return-value]
        str, BeforeValidator(_clean), Field(max_length=longest, min_length=shortest)
    ]


Id = Annotated[str, Field(pattern=r"^[\w.:-]{1,80}$")]


class Whose(Input):
    owner: Id
    person: Id


class Log(Input):
    title: words(80, 1)
    text: words(20_000)


class MessageIn(Whose):
    text: words(5000) = ""
    files: Annotated[list[UUID], Field(max_length=4)] = []

    @model_validator(mode="after")
    def says_something(self) -> "MessageIn":
        if not self.text and not self.files:
            raise ValueError("EMPTY")
        return self


class TicketIn(MessageIn):
    title: words(120, 1)
    name: words(120) = ""
    """Of the person, as well as the email, for the team to know who it is"""
    email: words(254) = ""
    rows: Annotated[list[tuple[words(60, 1), words(500)]], Field(max_length=60)] = []
    """What the project knows about the problem, such as the version and the browser"""
    logs: Annotated[list[Log], Field(max_length=6)] = []


class FileOut(Output):
    id: UUID
    kind: Literal["image", "audio"]


class TicketOut(Output):
    id: UUID
    title: str
    status: Literal["open", "working", "solved"]
    created_at: datetime
    working_at: datetime | None
    solved_at: datetime | None
    updated_at: datetime
    """The last news of it"""
    has_news: bool
    is_closed: bool
    """The person already knows that it was solved"""
    answer: str = ""
    """The last thing that the team said"""


class MessageOut(Output):
    id: UUID
    author: Literal["person", "team"]
    text: str
    files: list[Literal["image", "audio"]]
    created_at: datetime


class WholeTicket(TicketOut):
    messages: list[MessageOut]
