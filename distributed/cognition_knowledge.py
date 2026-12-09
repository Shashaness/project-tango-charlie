"""Curated character knowledge and grounding checks for terminal dialogue."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .characters import load_characters
from .protocol import identifier, unique_pairs

PACKS = {"NPC-007": Path(__file__).with_name("baker_bob_knowledge.json")}
DEVELOPER_LANGUAGE = re.compile(
    r"\b(?:provisional|workstation selection|internal objective|eligible workstation|"
    r"specification prompt|(?:determine|determining) which workstation|"
    r"which workstation (?:can|could) support heavy breads?|"
    r"BOB2(?:\.\d+)?|runtime|simulation|placeholder|"
    r"developer|deployment|implementation|language model)\b",
    re.IGNORECASE,
)
UNSUPPORTED_CLAIMS = re.compile(
    r"\b(?:"
    r"(?:flight|gate|boarding)\s+[A-Z]?\d+|next (?:airport )?gate|"
    r"(?:flights?|passengers?) (?:are |is )?(?:boarding|departing|proceeding|landing)|"
    r"(?:airport|airfield) (?:is |has )?(?:operational|open for (?:flights|passengers))|"
    r"(?:planes|flights) (?:still |regularly )?(?:fly out|take off)|"
    r"forced[- ]convection|steam[- ]injection|thermostat|"
    r"\d+(?:\.\d+)?\s*(?:°\s*[CF]|degrees|volts?|kilowatts?|megawatts?|liters? per|loaves? per)|"
    r"(?:cruiser|ship) (?:was called|was named|crashed in)\s+\w+|"
    r"(?:wife|daughter)(?:'s|’s) name is\s+\w+|"
    r"(?:in stock|available for sale|on sale today)|"
    r"(?:bread|loaves|pastries|buns|rolls|cakes|sourdough|baguettes|pies|pretzels)"
    r" (?:are |is )?(?:available today|ready to buy)|"
    r"(?:we|I) (?:(?:might|may) )?(?:have|sell|stock|offer|serve|carry) (?:fresh |some |hot )?"
    r"(?:bread|loaves|pastries|buns|rolls|cakes|sourdough|baguettes|pies|pretzels)|"
    r"(?:we|I) (?:just |already |have |have just |have already )?"
    r"(?:baked|made|produced|cooked) (?:up |the |some |fresh )?"
    r"(?:bread|loaves|pastries|buns|rolls|cakes|sourdough|baguettes|pies|pretzels)|"
    r"I (?:just |already |have )?(?:mixed (?:the |some )?dough|consumed (?:the )?ingredients)"
    r")\b",
    re.IGNORECASE,
)
QUALIFIER = re.compile(
    r"\b(?:no|not|never|without|unknown|unsure|unconfirmed|can't|cannot|don't|doesn't|haven't)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Equipment:
    name: str
    description: str
    authored_refs: tuple[str, ...]


@dataclass(frozen=True)
class Knowledge:
    world: tuple[str, ...]
    equipment: tuple[Equipment, ...]

    def for_dialogue(self):
        return {
            "known_world": list(self.world),
            "known_equipment": [
                {"name": item.name, "description": item.description} for item in self.equipment
            ],
        }


def short_text(value):
    return (
        isinstance(value, str) and bool(value.strip()) and len(value) <= 500 and value.isprintable()
    )


def indexed(rows, expected):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 16:
        raise ValueError
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != expected | {"id"}:
            raise ValueError
        identifier(row["id"])
        if row["id"] in result or not short_text(row["description"]):
            raise ValueError
        result[row["id"]] = row
    return result


def load_knowledge(character):
    """Validate the character's allowlisted knowledge without opening its source lore."""
    try:
        with PACKS[character].open("rb") as stream:
            content = stream.read(16_385)
        if len(content) > 16_384:
            raise ValueError
        data = json.loads(content, object_pairs_hook=unique_pairs)
        if (
            set(data) != {"version", "character_id", "world_facts", "known_world", "equipment"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or data["character_id"] != load_characters()[character].id
        ):
            raise ValueError
        facts = indexed(data["world_facts"], {"description", "source"})
        allowed = data["known_world"]
        if (
            not all(short_text(fact["source"]) for fact in facts.values())
            or not isinstance(allowed, list)
            or len(set(allowed)) != len(allowed)
            or any(key not in facts for key in allowed)
        ):
            raise ValueError
        equipment = []
        for row in indexed(data["equipment"], {"name", "description", "authored_refs"}).values():
            refs = row["authored_refs"]
            if not short_text(row["name"]) or not isinstance(refs, list) or len(refs) > 4:
                raise ValueError
            for ref in refs:
                identifier(ref)
            equipment.append(Equipment(row["name"], row["description"], tuple(refs)))
        return Knowledge(tuple(facts[key]["description"] for key in allowed), tuple(equipment))
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Invalid knowledge pack for the selected character.") from None


def grounded_reply(text):
    """Screen common unsupported assertions. This is not a semantic verifier."""
    text = text.replace("’", "'")
    if DEVELOPER_LANGUAGE.search(text):
        return False
    for clause in re.split(r"[.!?;:,\n]|[—–]", text, flags=re.IGNORECASE):
        for match in UNSUPPORTED_CLAIMS.finditer(clause):
            if not QUALIFIER.search(clause[: match.start()]):
                return False
    return True
