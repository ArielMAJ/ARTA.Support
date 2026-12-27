"""
The projects that keep tickets here, each one with its keys. They are only registered in
the settings, so nobody can register one from the internet.
"""

import secrets
from hashlib import sha256
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


class Project(BaseModel):
    # So that a key written in the wrong place isn't shown in the error
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    id: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
    """Separates the tickets of each project, and is their label in Jira"""
    name: Annotated[str, Field(min_length=1, max_length=60)]
    keys_sha256: Annotated[
        list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]],
        Field(min_length=1, max_length=5),
    ]
    """Only what is needed to recognize the keys. More than one is for changing a key
    without stopping the project"""
    board: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")] = "SUP"
    """The key of the project in Jira"""


def hash_key(key: str) -> str:
    """Enough for keys that are long and random, as `new_key` makes them."""
    return sha256(key.encode()).hexdigest()


def new_key() -> str:
    return f"support_{secrets.token_urlsafe(32)}"


def find_project(projects: list[Project], key: str) -> Project | None:
    hashed, found = hash_key(key), None
    # Always all of them, so the time it takes says nothing
    for project in projects:
        for known in project.keys_sha256:
            if secrets.compare_digest(hashed, known):
                found = project
    return found


def read_projects(text: str) -> list[Project]:
    if not text.strip():
        return []
    try:
        projects = TypeAdapter(list[Project]).validate_json(text)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, one['loc']))}: {one['msg']}"
            for one in error.errors(include_input=False, include_url=False)
        )
        raise ValueError(f"PROJECTS is wrong. {problems}") from None
    ids = [one.id for one in projects]
    keys = [key for one in projects for key in one.keys_sha256]
    for name, values in (("id", ids), ("key", keys)):
        if len(set(values)) != len(values):
            raise ValueError(f"PROJECTS is wrong. The same {name} is there twice")
    return projects


if __name__ == "__main__":
    # `make key`
    key = new_key()
    print(f"Key, only for the project:   {key}")
    print(f"For keys_sha256 in PROJECTS: {hash_key(key)}")
