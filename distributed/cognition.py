"""Character cognition contracts and deterministic development provider."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .characters import load_characters

PROFILES = {"NPC-007": Path(__file__).with_name("baker_bob_persona.json")}
MAX_TURN_BYTES = 1024
MAX_HISTORY = 6
MAX_REPLY_BYTES = 1536


@dataclass(frozen=True)
class Observation:
    character: str
    building: str
    zone: str
    position: tuple
    yaw: float
    activity: str
    target: str
    outcome: str
    destinations: tuple
    nearby: tuple


@dataclass(frozen=True)
class Intention:
    target: str


@dataclass(frozen=True)
class Persona:
    name: str
    biography: tuple[str, ...]
    personality: tuple[str, ...]
    objectives: tuple[str, ...]
    unresolved: tuple[str, ...]


def load_persona(character, path=None):
    """Load an authored persona bound to the existing character registry."""
    try:
        source = Path(path) if path is not None else PROFILES[character]
        with source.open("rb") as stream:
            data = stream.read(16_385)
        if len(data) > 16_384:
            raise ValueError
        value = json.loads(data)
        identity = load_characters()[character]
        groups = ("biography", "personality", "objectives", "unresolved")
        if (
            set(value) != {"version", "character", "character_id", "name", *groups}
            or type(value["version"]) is not int
            or value["version"] != 1
            or value["character"] != character
            or value["character_id"] != identity.id
            or value["name"] != identity.name
            or any(
                not isinstance(value[key], list)
                or not 1 <= len(value[key]) <= 12
                or any(
                    not isinstance(item, str)
                    or not item.strip()
                    or len(item) > 500
                    or not item.isprintable()
                    for item in value[key]
                )
                for key in groups
            )
        ):
            raise ValueError
        return Persona(value["name"], *(tuple(value[key]) for key in groups))
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Invalid persona for the selected character.") from None


class CognitionProvider(Protocol):
    def decide(self, observation: Observation) -> Intention: ...

    def reply(
        self,
        text: str,
        history: tuple[tuple[str, str], ...],
        *,
        observation: Observation | None = None,
    ) -> str: ...


class WorkstationRounds:
    """Stable development behavior, with a canned terminal diagnostic reply."""

    def decide(self, observation):
        options = sorted(observation.destinations)
        if not options:
            return Intention("wait")
        target = next((name for name in options if name > observation.target), options[0])
        if target == observation.target and len(options) == 1:
            return Intention("wait")
        return Intention(target)

    def reply(self, text, history, *, observation=None):
        return "Welcome to my bakery. I used to work in a ship's galley. What brings you here?"

    def reply_with_memory(self, text, history, *, observation, memories):
        for memory in memories:
            if memory["provenance"] == "participant_claim":
                return f"I remember you said, “{memory['text']}”"
        return self.reply(text, history, observation=observation)
