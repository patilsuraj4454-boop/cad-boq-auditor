"""ASCII DXF parsing and per-entity geometry.

A DXF file is a flat list of alternating lines: a group code, then its
value.  Group code ``0`` starts a new entity and its value is the entity
type (``LINE``, ``CIRCLE``, ``TEXT`` and so on).  This module turns that
stream into :class:`models.Entity` objects and measures each entity:
lengths for linework, areas for closed shapes, and text or block names
where relevant.

Supported entity types: LINE, CIRCLE, ARC, LWPOLYLINE, POLYLINE (with
its VERTEX / SEQEND followers), POINT, TEXT, MTEXT and INSERT.  Unknown
types are still counted by the caller, they simply have no geometry.
"""

import math

from models import Entity


# Structural records that frame the drawing rather than describe geometry.
STRUCTURAL_TYPES = {"SECTION", "ENDSEC", "EOF", "TABLE", "ENDTAB", "BLOCK", "ENDBLK"}


def _group_code_pairs(text):
    """Split raw DXF text into ``(code, value)`` pairs.

    Blank lines are dropped first.  If the file has an odd number of
    remaining lines the final dangling line is ignored rather than
    raising, so a slightly truncated file still parses.
    """
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line != ""]
    pairs = []
    index = 0
    while index + 1 < len(lines):
        pairs.append((lines[index], lines[index + 1]))
        index += 2
    return pairs


def parse_entities(text):
    """Parse DXF ``text`` into a list of :class:`models.Entity` objects.

    POLYLINE entities absorb the VERTEX records that follow them (up to
    SEQEND) into their ``vertices`` list, so callers see one entity per
    drawn polyline instead of one per vertex.
    """
    entities = []
    current = None
    for code, value in _group_code_pairs(text):
        if code == "0":
            if current is not None:
                entities.append(current)
            current = Entity(type=value.upper())
        elif current is not None:
            current.data.append((code, value))
    if current is not None:
        entities.append(current)
    return _merge_polyline_vertices(entities)


def _merge_polyline_vertices(entities):
    """Fold VERTEX / SEQEND records into their parent POLYLINE."""
    merged = []
    open_polyline = None
    for entity in entities:
        if entity.type == "POLYLINE":
            open_polyline = entity
            merged.append(entity)
        elif entity.type == "VERTEX" and open_polyline is not None:
            open_polyline.vertices.append(
                (entity.number("10"), entity.number("20"))
            )
        elif entity.type == "SEQEND":
            open_polyline = None
        else:
            merged.append(entity)
    return merged


def parse_dxf(text):
    """Parse DXF ``text`` into plain dictionaries.

    This is the long-standing public shape: each entity is
    ``{"type": ..., "data": [(code, value), ...]}``.
    """
    return [entity.to_dict() for entity in parse_entities(text)]


def is_structural(entity):
    """True for framing records such as SECTION, ENDSEC and EOF."""
    return entity.type in STRUCTURAL_TYPES


def _distance(first, second):
    """Euclidean distance between two ``(x, y)`` points."""
    return math.hypot(second[0] - first[0], second[1] - first[1])


def line_length(entity):
    """Length of a LINE between its start (10/20) and end (11/21)."""
    start = (entity.number("10"), entity.number("20"))
    end = (entity.number("11"), entity.number("21"))
    return _distance(start, end)


def circle_measurements(entity):
    """Return ``(circumference, area)`` for a CIRCLE from radius code 40."""
    radius = entity.number("40")
    return 2.0 * math.pi * radius, math.pi * radius * radius


def arc_measurements(entity):
    """Return ``(arc length, sector area)`` for an ARC.

    Group code 40 is the radius, 50 the start angle and 51 the end
    angle, both in degrees.  The sweep wraps past 360 degrees, and a
    zero sweep is treated as a full circle.
    """
    radius = entity.number("40")
    start_angle = entity.number("50")
    end_angle = entity.number("51")
    sweep_degrees = (end_angle - start_angle) % 360.0
    if sweep_degrees == 0.0:
        sweep_degrees = 360.0
    sweep_radians = math.radians(sweep_degrees)
    length = radius * sweep_radians
    sector_area = 0.5 * radius * radius * sweep_radians
    return length, sector_area


def lwpolyline_vertices(entity):
    """Vertex list of an LWPOLYLINE from its repeated 10/20 pairs."""
    vertices = []
    pending_x = None
    for code, value in entity.data:
        if code == "10":
            pending_x = float(value)
        elif code == "20" and pending_x is not None:
            vertices.append((pending_x, float(value)))
            pending_x = None
    return vertices


def polyline_vertices(entity):
    """Vertex list for either polyline flavour."""
    if entity.type == "LWPOLYLINE":
        return lwpolyline_vertices(entity)
    return list(entity.vertices)


def polyline_is_closed(entity):
    """True when the closed flag (bit 1 of group code 70) is set."""
    flags = int(entity.number("70"))
    return bool(flags & 1)


def polyline_measurements(entity):
    """Return ``(perimeter, enclosed area)`` for a polyline.

    Open polylines report the length along their segments and zero
    area.  Closed polylines add the closing segment and report the
    enclosed area from the shoelace formula.
    """
    vertices = polyline_vertices(entity)
    if len(vertices) < 2:
        return 0.0, 0.0
    closed = polyline_is_closed(entity)
    length = 0.0
    for index in range(len(vertices) - 1):
        length += _distance(vertices[index], vertices[index + 1])
    area = 0.0
    if closed:
        length += _distance(vertices[-1], vertices[0])
        shoelace = 0.0
        for index in range(len(vertices)):
            x1, y1 = vertices[index]
            x2, y2 = vertices[(index + 1) % len(vertices)]
            shoelace += x1 * y2 - x2 * y1
        area = abs(shoelace) / 2.0
    return length, area


def entity_text(entity):
    """Text carried by a TEXT or MTEXT entity, or an empty string.

    MTEXT splits long strings across repeated group code 3 chunks with
    the final chunk in group code 1, so the chunks are joined in order.
    """
    if entity.type == "MTEXT":
        chunks = entity.values("3") + entity.values("1")
        return "".join(chunks)
    if entity.type == "TEXT":
        return entity.first("1", "") or ""
    return ""


def block_name(entity):
    """Block name referenced by an INSERT entity (group code 2)."""
    return entity.first("2", "block") or "block"


def entity_geometry(entity):
    """Return ``(length, area)`` measured for one entity.

    Length means the drawn linework length (circumference for a
    circle, arc length for an arc, perimeter for a closed polyline).
    Area is zero for open or point-like entities.
    """
    if entity.type == "LINE":
        return line_length(entity), 0.0
    if entity.type == "CIRCLE":
        return circle_measurements(entity)
    if entity.type == "ARC":
        return arc_measurements(entity)
    if entity.type in ("LWPOLYLINE", "POLYLINE"):
        return polyline_measurements(entity)
    return 0.0, 0.0


def length_key(entity):
    """Key under which this entity's length is totalled, or ``None``."""
    keys = {
        "LINE": "LINE",
        "CIRCLE": "CIRCLE_circumference",
        "ARC": "ARC",
        "LWPOLYLINE": "LWPOLYLINE",
        "POLYLINE": "POLYLINE",
    }
    return keys.get(entity.type)
