from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Ticket(Base):
    """What someone of a project asked for. In Jira it is an item of the board."""

    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_person", "project", "owner", "person", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    """Chosen by the project, so that asking again doesn't open another one"""
    project: Mapped[str] = mapped_column(String(40))
    owner: Mapped[str] = mapped_column(String(80))
    """Such as a company. An id of the project, and never a name"""
    person: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10), default="open")
    details: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    """Who it is and what the project knows about the problem. Only until Jira has it"""

    jira_key: Mapped[str | None] = mapped_column(String(30), unique=True)
    jira_updated: Mapped[str] = mapped_column(String(40), default="")
    checked_at: Mapped[datetime | None]

    working_at: Mapped[datetime | None]
    solved_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    """When the person was told that it was solved"""
    team_at: Mapped[datetime | None]
    """The last news from the team"""
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    author: Mapped[str] = mapped_column(String(6))
    """`person` or `team`"""
    text: Mapped[str] = mapped_column(Text)
    files: Mapped[list] = mapped_column(JSONB, default=list)
    """The kind of each one: `image` or `audio`"""
    comment_id: Mapped[str | None] = mapped_column(String(30))
    """In Jira, for the ones of the team"""
    in_jira: Mapped[bool] = mapped_column(default=False)
    emailed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class File(Base):
    """Only until Jira has it, or for two days when nobody sent it"""

    __tablename__ = "files"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project: Mapped[str] = mapped_column(String(40))
    owner: Mapped[str] = mapped_column(String(80))
    person: Mapped[str] = mapped_column(String(80))
    message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    mime: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
