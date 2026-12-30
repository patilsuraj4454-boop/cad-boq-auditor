"""Parsing named room dimensions out of free text.

Floor plans and drawing labels both write room sizes as text, for
example ``Kitchen: 10x11 ft`` or ``Living Room 15 x 12 ft``.  This
module finds those statements, normalises the room name and unit, and
hands back :class:`models.Dimension` objects (or dictionaries through
the public ``parse_dimensions`` wrapper).
"""

import re

from models import Dimension, normalise_unit


# A room name, an optional separator, then width x height and an
# optional unit.  Longer unit spellings come first in the alternation
# so that "metres" is not matched as just "m".
DIMENSION_PATTERN = re.compile(
    r"(?P<name>[A-Za-z][A-Za-z ]*?)"
    r"\s*[:\-]?\s*"
    r"(?P<width>\d+(?:\.\d+)?)"
    r"\s*[xX×]\s*"
    r"(?P<height>\d+(?:\.\d+)?)"
    r"\s*(?P<unit>millimetres?|millimeters?|centimetres?|centimeters?"
    r"|metres?|meters?|inches|inch|feet|foot|mm|cm|ft|in|m)?"
    r"\b",
    re.IGNORECASE,
)


def normalise_room_name(name):
    """Tidy a room name so spellings from two sources group together.

    Whitespace is collapsed and the name is title-cased, so
    ``"living  ROOM"`` and ``"Living Room"`` become the same key.
    """
    collapsed = " ".join(name.strip().split())
    return collapsed.title()


def parse_dimension_objects(text):
    """Return every dimension found in ``text`` as Dimension objects.

    One dimension is taken per line, matching how floor-plan notes and
    drawing labels are written.  Lines without a ``width x height``
    pattern are ignored.
    """
    dimensions = []
    for line in text.splitlines():
        match = DIMENSION_PATTERN.search(line)
        if match is None:
            continue
        name = normalise_room_name(match.group("name"))
        if not name:
            continue
        dimensions.append(
            Dimension(
                name=name,
                width=float(match.group("width")),
                height=float(match.group("height")),
                unit=normalise_unit(match.group("unit")),
                source=line.strip(),
            )
        )
    return dimensions


def parse_dimensions(text):
    """Return every dimension in ``text`` as a list of dictionaries.

    Each dictionary carries the original ``name`` / ``w`` / ``h`` /
    ``unit`` / ``source`` fields plus computed ``area``, ``perimeter``
    and metre conversions (``width_m``, ``height_m``, ``area_m2`` and
    ``perimeter_m``).
    """
    return [dimension.to_dict() for dimension in parse_dimension_objects(text)]


def side_difference_m(first, second):
    """Largest side-by-side difference between two dimensions, in metres.

    Sides are compared shortest-to-shortest, so a room rotated between
    sources (12x10 versus 10x12) shows no difference.  Comparing in
    metres means 10 ft and 3.048 m also agree.
    """
    first_sides = first.sorted_sides_m()
    second_sides = second.sorted_sides_m()
    differences = [
        abs(first_sides[index] - second_sides[index]) for index in range(2)
    ]
    return max(differences)


def dimensions_agree(first, second, tolerance_m):
    """True when two dimensions match within ``tolerance_m`` metres."""
    return side_difference_m(first, second) <= tolerance_m
