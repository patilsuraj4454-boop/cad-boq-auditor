"""Bill-of-quantities aggregation over a parsed DXF drawing.

``boq_from_dxf`` walks every entity once and totals:

* ``entity_counts`` - how many of each type, with INSERT blocks also
  counted per block name (for example ``INSERT:DOOR``),
* ``lengths`` - drawn linework length per type,
* ``areas`` - enclosed area per type,
* ``texts`` - every TEXT / MTEXT label, in file order,
* ``layers`` - counts, length and area broken down by layer,
* ``blocks`` - insert counts per block name,
* ``boq_items`` - priced-style line items with a unit and quantity,
  grouped by item and layer.
"""

import collections

from dxf_parser import (
    block_name,
    entity_geometry,
    entity_text,
    is_structural,
    length_key,
    parse_entities,
)
from models import BoqLineItem


def _describe_entity(entity, length, area):
    """Describe one entity as a BOQ line: item, category, unit, quantity.

    Linework is measured by length, closed shapes by area, and
    countable things (points, block inserts, labels) by number.
    Returns ``None`` for entity types that carry no quantity.
    """
    if entity.type == "LINE":
        return "Linework", "Linework", "units", length
    if entity.type == "ARC":
        return "Arc linework", "Linework", "units", length
    if entity.type == "CIRCLE":
        return "Circular features", "Areas", "sq units", area
    if entity.type in ("LWPOLYLINE", "POLYLINE"):
        if area > 0:
            return "Polyline enclosures", "Areas", "sq units", area
        return "Polyline linework", "Linework", "units", length
    if entity.type == "POINT":
        return "Points", "Countable items", "nr", 1.0
    if entity.type == "INSERT":
        item = "Block insert: " + block_name(entity)
        return item, "Countable items", "nr", 1.0
    if entity.type in ("TEXT", "MTEXT"):
        return "Text labels", "Countable items", "nr", 1.0
    return None


def _round_totals(totals):
    """Round every value in a totals mapping to three decimals."""
    return {key: round(value, 3) for key, value in sorted(totals.items())}


def boq_from_dxf(text):
    """Build the bill of quantities for DXF ``text``.

    Structural records (SECTION, ENDSEC, EOF and friends) frame the
    drawing and are not counted as geometry.
    """
    entity_counts = collections.Counter()
    lengths = collections.defaultdict(float)
    areas = collections.defaultdict(float)
    texts = []
    blocks = collections.Counter()
    layer_totals = {}
    line_items = {}

    for entity in parse_entities(text):
        if is_structural(entity):
            continue
        entity_counts[entity.type] += 1
        length, area = entity_geometry(entity)

        key = length_key(entity)
        if key is not None and length:
            lengths[key] += length
        if area:
            areas[entity.type] += area

        if entity.type in ("TEXT", "MTEXT"):
            label = entity_text(entity)
            if label:
                texts.append(label)
        if entity.type == "INSERT":
            name = block_name(entity)
            blocks[name] += 1
            entity_counts["INSERT:" + name] += 1

        layer = layer_totals.setdefault(
            entity.layer,
            {"count": 0, "length": 0.0, "area": 0.0, "entity_types": {}},
        )
        layer["count"] += 1
        layer["length"] += length
        layer["area"] += area
        types = layer["entity_types"]
        types[entity.type] = types.get(entity.type, 0) + 1

        described = _describe_entity(entity, length, area)
        if described is not None:
            item, category, unit, quantity = described
            item_key = (category, item, unit, entity.layer)
            line_item = line_items.get(item_key)
            if line_item is None:
                line_item = BoqLineItem(
                    item=item,
                    category=category,
                    unit=unit,
                    quantity=0.0,
                    count=0,
                    layer=entity.layer,
                )
                line_items[item_key] = line_item
            line_item.quantity += quantity
            line_item.count += 1

    layers = {}
    for layer_name in sorted(layer_totals):
        totals = layer_totals[layer_name]
        layers[layer_name] = {
            "count": totals["count"],
            "length": round(totals["length"], 3),
            "area": round(totals["area"], 3),
            "entity_types": dict(sorted(totals["entity_types"].items())),
        }

    ordered_items = [line_items[key] for key in sorted(line_items)]

    return {
        "entity_counts": dict(sorted(entity_counts.items())),
        "lengths": _round_totals(lengths),
        "areas": _round_totals(areas),
        "texts": texts,
        "blocks": dict(sorted(blocks.items())),
        "layers": layers,
        "boq_items": [item.to_dict() for item in ordered_items],
        "total_length": round(sum(lengths.values()), 3),
        "total_area": round(sum(areas.values()), 3),
    }
