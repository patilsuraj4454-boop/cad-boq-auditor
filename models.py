"""Data models shared by the CAD / BOQ auditor modules.

The public functions in :mod:`auditor` return plain dictionaries so that
results stay easy to serialise to JSON and to consume from other scripts.
Internally the code works with the small dataclasses defined here, and each
one knows how to convert itself back to that dictionary shape.
"""

from dataclasses import dataclass, field


# Multiplicative factors converting a length in the given unit to metres.
UNIT_TO_METRES = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
    "in": 0.0254,
    "ft": 0.3048,
}

# Spellings accepted in dimension text, mapped to the canonical unit code.
UNIT_ALIASES = {
    "mm": "mm",
    "millimetre": "mm",
    "millimetres": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "cm": "cm",
    "centimetre": "cm",
    "centimetres": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "m": "m",
    "metre": "m",
    "metres": "m",
    "meter": "m",
    "meters": "m",
    "in": "in",
    "inch": "in",
    "inches": "in",
    "ft": "ft",
    "foot": "ft",
    "feet": "ft",
}


def normalise_unit(unit):
    """Return the canonical unit code for ``unit`` (defaulting to feet)."""
    if not unit:
        return "ft"
    return UNIT_ALIASES.get(unit.strip().lower(), "ft")


def to_metres(value, unit):
    """Convert ``value`` expressed in ``unit`` to metres."""
    return value * UNIT_TO_METRES[normalise_unit(unit)]


@dataclass
class Entity:
    """One DXF entity: a type name plus its ordered group-code pairs.

    ``data`` keeps every ``(code, value)`` pair exactly as it appeared in
    the file, because DXF reuses the same group code many times (for
    example the vertex coordinates of a polyline).
    """

    type: str
    data: list = field(default_factory=list)
    vertices: list = field(default_factory=list)

    def values(self, code):
        """Return every value stored under group ``code``, in file order."""
        return [value for group_code, value in self.data if group_code == code]

    def first(self, code, default=None):
        """Return the first value stored under group ``code``."""
        found = self.values(code)
        if found:
            return found[0]
        return default

    def number(self, code, default=0.0):
        """Return the first value under group ``code`` as a float."""
        raw = self.first(code)
        if raw is None:
            return default
        try:
            return float(raw)
        except ValueError:
            return default

    @property
    def layer(self):
        """Layer name from group code 8, defaulting to layer ``0``."""
        return self.first("8", "0") or "0"

    def to_dict(self):
        """Return the legacy dictionary shape used by ``parse_dxf``."""
        return {"type": self.type, "data": list(self.data)}


@dataclass
class Dimension:
    """A named rectangular dimension such as ``Kitchen: 10x11 ft``."""

    name: str
    width: float
    height: float
    unit: str = "ft"
    source: str = ""

    @property
    def area(self):
        """Floor area in square units of the stated unit."""
        return self.width * self.height

    @property
    def perimeter(self):
        """Perimeter in the stated unit."""
        return 2.0 * (self.width + self.height)

    @property
    def width_m(self):
        """Width converted to metres."""
        return to_metres(self.width, self.unit)

    @property
    def height_m(self):
        """Height converted to metres."""
        return to_metres(self.height, self.unit)

    @property
    def area_m2(self):
        """Floor area converted to square metres."""
        return self.width_m * self.height_m

    @property
    def perimeter_m(self):
        """Perimeter converted to metres."""
        return 2.0 * (self.width_m + self.height_m)

    def sorted_sides_m(self):
        """Both sides in metres, shortest first.

        Sorting makes the comparison orientation-insensitive, so a room
        written as 12x10 in one source and 10x12 in another is not
        reported as a mismatch.
        """
        return tuple(sorted((self.width_m, self.height_m)))

    def to_dict(self):
        """Return the public dictionary shape for one dimension."""
        return {
            "name": self.name,
            "w": self.width,
            "h": self.height,
            "unit": self.unit,
            "source": self.source,
            "area": round(self.area, 3),
            "perimeter": round(self.perimeter, 3),
            "width_m": round(self.width_m, 4),
            "height_m": round(self.height_m, 4),
            "area_m2": round(self.area_m2, 4),
            "perimeter_m": round(self.perimeter_m, 4),
        }


@dataclass
class BoqLineItem:
    """One bill-of-quantities line: an item, its unit and its quantity."""

    item: str
    category: str
    unit: str
    quantity: float
    count: int = 0
    layer: str = "0"

    def to_dict(self):
        """Return the public dictionary shape for one BOQ line."""
        return {
            "item": self.item,
            "category": self.category,
            "unit": self.unit,
            "quantity": round(self.quantity, 3),
            "count": self.count,
            "layer": self.layer,
        }


@dataclass
class MismatchFlag:
    """A room whose stated dimensions disagree between sources."""

    room: str
    values: list
    severity: str
    area_spread_percent: float
    max_side_difference_m: float
    observations: int

    def to_dict(self):
        """Return the public dictionary shape for one mismatch flag."""
        return {
            "room": self.room,
            "issue": "dimension mismatch",
            "values": self.values,
            "severity": self.severity,
            "area_spread_percent": round(self.area_spread_percent, 2),
            "max_side_difference_m": round(self.max_side_difference_m, 4),
            "observations": self.observations,
        }
