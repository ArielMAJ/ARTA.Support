import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.projects import Project
from src.database.engine import session
from src.database.models import File, Message
from src.exceptions.errors import ApiError, NotFound
from src.schemas.tickets import FileOut, Whose

MAX_BYTES = 4 * 1024 * 1024
"""Together. What a request can have on Vercel, with some room"""
UNUSED_FOR = timedelta(days=2)
EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "audio/wav": "wav",
    "audio/mp4": "m4a",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/aac": "aac",
}
_SIGNATURES = (
    (re.compile(rb"\xff\xd8\xff"), "image/jpeg"),
    (re.compile(rb"\x89PNG\r\n\x1a\n"), "image/png"),
    (re.compile(rb"RIFF....WEBP", re.S), "image/webp"),
    (re.compile(rb"....ftyp(heic|heix|mif1|hevc)", re.S), "image/heic"),
    (re.compile(rb"RIFF....WAVE", re.S), "audio/wav"),
    (re.compile(rb"....ftyp", re.S), "audio/mp4"),
    (re.compile(rb"\x1a\x45\xdf\xa3"), "audio/webm"),
    (re.compile(rb"OggS"), "audio/ogg"),
    (re.compile(rb"ID3|\xff[\xfb\xf3\xf2]"), "audio/mpeg"),
    (re.compile(rb"\xff[\xf1\xf9]"), "audio/aac"),
)


def recognize(data: bytes) -> str:
    """By what is inside, as the name and the type that arrive can be anything."""
    for signature, mime in _SIGNATURES:
        if signature.match(data):
            return mime
    raise ApiError("This kind of file isn't accepted.", code="BAD_FILE", status=415)


async def keep(project: Project, whose: Whose, found: list[bytes]) -> list[FileOut]:
    if sum(map(len, found)) > MAX_BYTES:
        raise ApiError("This is too large.", code="TOO_LARGE", status=413)
    made = [
        File(
            project=project.id,
            owner=whose.owner,
            person=whose.person,
            mime=recognize(data),
            data=data,
        )
        for data in found
        if data
    ]
    async with session() as db:
        old = datetime.now(UTC) - UNUSED_FOR
        await db.execute(
            delete(File).where(File.message_id.is_(None), File.created_at < old)
        )
        db.add_all(made)
        await db.flush()
    return [FileOut(id=one.id, kind=one.mime.split("/")[0]) for one in made]


async def use(
    db: AsyncSession, project: Project, whose: Whose, message: Message, ids: list[UUID]
) -> None:
    """Puts them in a message. Only the ones that the same person sent."""
    if not ids:
        return
    found = list(
        await db.scalars(
            select(File)
            .where(
                File.id.in_(ids),
                File.project == project.id,
                File.owner == whose.owner,
                File.person == whose.person,
                File.message_id.is_(None),
            )
            .with_for_update()
        )
    )
    if len(found) != len(set(ids)):
        raise NotFound()
    for one in found:
        one.message_id = message.id
    message.files = [one.mime.split("/")[0] for one in found]
