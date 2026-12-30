"""Human-readable rendering of an audit result.

Two renderings are offered over the same dictionary produced by
:func:`audit_engine.audit`: a plain-text report for terminals and log
files, and a Markdown report for documents and issue trackers.  The
JSON form needs no renderer, since the audit result already is a plain
dictionary.
"""


def _entity_count_lines(result):
    """Lines listing how many entities of each type were found."""
    lines = []
    for entity_type, count in result["entity_counts"].items():
        lines.append("  " + entity_type + ": " + str(count))
    return lines


def _boq_item_rows(result):
    """BOQ line items as ``(item, layer, quantity, unit, count)`` rows."""
    rows = []
    for item in result.get("boq_items", []):
        rows.append(
            (
                item["item"],
                item["layer"],
                str(item["quantity"]),
                item["unit"],
                str(item["count"]),
            )
        )
    return rows


def _room_rows(result):
    """Rooms as ``(name, size, area, perimeter, observations)`` rows."""
    rows = []
    for name in sorted(result.get("rooms", {})):
        room = result["rooms"][name]
        size = str(room["w"]) + " x " + str(room["h"]) + " " + room["unit"]
        rows.append(
            (
                name,
                size,
                str(room["area"]) + " sq " + room["unit"],
                str(room["perimeter"]) + " " + room["unit"],
                str(room.get("observations", 1)),
            )
        )
    return rows


def _flag_lines(result):
    """One descriptive line per dimension mismatch flag."""
    lines = []
    for flag in result.get("mismatch_flags", []):
        values = ", ".join(
            str(width) + "x" + str(height) + " " + unit
            for width, height, unit in flag["values"]
        )
        line = (
            "  "
            + flag["room"]
            + ": dimension mismatch ("
            + flag.get("severity", "unknown")
            + "), stated as "
            + values
        )
        lines.append(line)
    return lines


def format_text_report(result):
    """Render an audit result as a plain-text report."""
    lines = []
    lines.append("CAD / BOQ Audit Report")
    lines.append("======================")
    lines.append("")
    lines.append("Entity counts:")
    lines.extend(_entity_count_lines(result) or ["  (none)"])
    lines.append("")
    lines.append("Lengths:")
    for key, value in result["lengths"].items():
        lines.append("  " + key + ": " + str(value))
    lines.append("  TOTAL: " + str(result.get("total_length", 0)))
    lines.append("")
    lines.append("Areas:")
    for key, value in result["areas"].items():
        lines.append("  " + key + ": " + str(value))
    lines.append("")
    lines.append("Bill of quantities:")
    for item, layer, quantity, unit, count in _boq_item_rows(result):
        lines.append(
            "  "
            + item
            + " [layer "
            + layer
            + "]: "
            + quantity
            + " "
            + unit
            + " ("
            + count
            + " entities)"
        )
    lines.append("")
    lines.append("Rooms:")
    for name, size, area, perimeter, observations in _room_rows(result):
        lines.append(
            "  "
            + name
            + ": "
            + size
            + ", area "
            + area
            + ", perimeter "
            + perimeter
            + ", observations "
            + observations
        )
    lines.append(
        "  Total room area: "
        + str(result.get("total_room_area", 0))
        + " ("
        + str(result.get("total_room_area_m2", 0))
        + " sq m)"
    )
    lines.append("")
    lines.append("Dimension mismatches:")
    lines.extend(_flag_lines(result) or ["  (none)"])
    return "\n".join(lines) + "\n"


def _markdown_table(headers, rows):
    """Build a Markdown table from header names and row tuples."""
    def escape(cell):
        return str(cell).replace("|", "\\|")

    lines = []
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(escape(cell) for cell in row) + " |")
    return lines


def format_markdown_report(result):
    """Render an audit result as a Markdown report."""
    lines = []
    lines.append("# CAD / BOQ Audit Report")
    lines.append("")
    lines.append("## Entity counts")
    lines.append("")
    count_rows = [
        (entity_type, count)
        for entity_type, count in result["entity_counts"].items()
    ]
    lines.extend(_markdown_table(["Entity", "Count"], count_rows))
    lines.append("")
    lines.append("## Bill of quantities")
    lines.append("")
    lines.extend(
        _markdown_table(
            ["Item", "Layer", "Quantity", "Unit", "Entities"],
            _boq_item_rows(result),
        )
    )
    lines.append("")
    lines.append("## Rooms")
    lines.append("")
    lines.extend(
        _markdown_table(
            ["Room", "Size", "Area", "Perimeter", "Observations"],
            _room_rows(result),
        )
    )
    lines.append("")
    lines.append(
        "Total room area: **"
        + str(result.get("total_room_area", 0))
        + "** ("
        + str(result.get("total_room_area_m2", 0))
        + " sq m)"
    )
    lines.append("")
    lines.append("## Dimension mismatches")
    lines.append("")
    flag_lines = _flag_lines(result)
    if flag_lines:
        for line in flag_lines:
            lines.append("-" + line)
    else:
        lines.append("No dimension mismatches found.")
    return "\n".join(lines) + "\n"
