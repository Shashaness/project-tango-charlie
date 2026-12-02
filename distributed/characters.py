"""Authored character definitions independent of the runtime world registry."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

SOURCE = Path(__file__).resolve().parents[1] / "assets/worlds/arrival/characters.json"


def uuid_v4(value):
    if not isinstance(value, str):
        return False
    try:
        identity = UUID(value)
    except ValueError:
        return False
    return identity.version == 4 and str(identity) == value


@dataclass(frozen=True)
class Character:
    id: str
    code: str
    name: str
    kind: str
    role: str
    responsibilities: tuple[str, ...]
    objective: str
    assigned_aircraft: str | None = None


def load_characters(path=SOURCE):
    document = json.loads(path.read_text(encoding="utf-8"))
    if type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("Unsupported character registry version")
    characters = {}
    ids = set()
    for row in document["characters"]:
        if not isinstance(row["responsibilities"], list):
            raise ValueError("Expected character responsibilities list")
        item = Character(**(row | {"responsibilities": tuple(row["responsibilities"])}))
        if (
            not uuid_v4(item.id)
            or not re.fullmatch(r"(?:CHAR|NPC)-[0-9]{3}", item.code)
            or item.kind not in {"human", "ai"}
            or item.code in characters
            or item.id in ids
            or not all(
                isinstance(text, str) and text.strip()
                for text in (item.name, item.role, item.objective, *item.responsibilities)
            )
            or not item.responsibilities
            or (item.assigned_aircraft is not None and not isinstance(item.assigned_aircraft, str))
        ):
            raise ValueError("Invalid or duplicate character definition")
        characters[item.code] = item
        ids.add(item.id)
    return characters
