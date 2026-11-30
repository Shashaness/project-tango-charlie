"""Campaign item products, instances, and their authoritative locations."""

import json
import math
from dataclasses import dataclass, field, replace
from enum import Enum


class Slot(str, Enum):
    WORLD = "world"
    RACK = "rack"
    CARRIED = "carried"
    VEHICLE = "vehicle"
    INSTALLED = "installed"
    INVENTORY = "inventory"
    CONTAINED = "contained"


@dataclass(frozen=True)
class Product:
    part_number: str
    name: str
    description: str
    category: str
    asset: str | None
    width_m: float | None
    length_m: float | None
    height_m: float | None
    mass_kg: float | None
    portable: bool
    compatibility: tuple = ()
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if any(
            not isinstance(value, str) or not value.strip()
            for value in (self.part_number, self.name, self.description, self.category)
        ):
            raise ValueError("Product requires a part number, name, description and category")
        if self.asset is not None and (not isinstance(self.asset, str) or not self.asset.strip()):
            raise ValueError("Invalid product asset")
        for value in (self.width_m, self.length_m, self.height_m, self.mass_kg):
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value) or value <= 0
            ):
                raise ValueError("Product dimensions and mass must be positive or unknown")
        if (
            type(self.portable) is not bool
            or not isinstance(self.metadata, dict)
            or not isinstance(self.compatibility, (list, tuple))
            or any(not isinstance(key, str) or not key for key in self.compatibility)
        ):
            raise ValueError("Invalid product capabilities")
        object.__setattr__(self, "compatibility", tuple(self.compatibility))


def load_products(path):
    products = {}
    for entry in json.loads(path.read_text()):
        product = Product(**entry)
        if product.part_number in products:
            raise ValueError(f"Duplicate product {product.part_number}")
        products[product.part_number] = product
    return products


@dataclass(frozen=True)
class Location:
    slot: Slot
    owner: str | None = None
    compartment: str | None = None


@dataclass(frozen=True)
class Container:
    location: Location
    name: str
    accepted_compatibility: str | None = None
    max_count: int | None = None
    max_mass_kg: float | None = None
    storage_dimensions_m: tuple | None = None
    access: tuple = ()
    volume: object = None


@dataclass(frozen=True)
class Item:
    identity: str
    part_number: str
    location: Location
    position: tuple
    state: object = None
    transport_m: float = 0.0

    @property
    def slot(self):
        return self.location.slot


class ItemRegistry:
    def __init__(self, products):
        self.products = products
        self.instances = {}
        self.containers = {}

    def contents(self, location):
        return tuple(key for key, item in self.instances.items() if item.location == location)

    def validate(self, instances):
        counts = {}
        for key, item in instances.items():
            if key != item.identity or item.part_number not in self.products:
                raise ValueError(f"Invalid item reference {key}")
            location = item.location
            if location == Location(Slot.WORLD):
                continue
            if location not in self.containers:
                raise ValueError(f"Unknown container for {key}")
            rule = self.containers[location]
            product = self.products[item.part_number]
            if not product.portable or (
                rule.accepted_compatibility is not None
                and rule.accepted_compatibility not in product.compatibility
            ):
                raise ValueError(f"Incompatible item {key}")
            counts[location] = counts.get(location, 0) + 1
            if rule.max_count is not None and counts[location] > rule.max_count:
                raise ValueError(f"Duplicate cargo in {location.slot.value}")
            visited = {key}
            while location.slot is Slot.CONTAINED:
                parent = location.owner
                if parent in visited or parent not in instances:
                    raise ValueError(f"Invalid containment chain for {key}")
                visited.add(parent)
                location = instances[parent].location

    def restore(self, instances):
        self.validate(instances)
        self.instances = instances

    def transfer(self, key, destination, *, position=None):
        item = self.instances[key]
        changes = {"location": destination}
        if position is not None:
            changes["position"] = position
        if destination.slot is Slot.VEHICLE and destination != item.location:
            changes["transport_m"] = 0.0
        self.restore(self.instances | {key: replace(item, **changes)})
