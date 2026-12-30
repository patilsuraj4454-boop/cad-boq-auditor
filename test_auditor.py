"""Tests for the CAD / BOQ auditor.

Run from this directory with::

    python3 -m unittest -v
"""

import math
import unittest

from auditor import (
    audit,
    boq_from_dxf,
    format_markdown_report,
    format_text_report,
    parse_dimensions,
    parse_dxf,
)


def read_sample(name):
    """Read one of the bundled sample files."""
    with open(name, "r", encoding="utf-8") as handle:
        return handle.read()


DXF = read_sample("sample.dxf")
PLAN = read_sample("floor_plan.txt")


def make_dxf(*entity_blocks):
    """Wrap raw entity group-code blocks in a minimal DXF envelope."""
    lines = ["0", "SECTION", "2", "ENTITIES"]
    for block in entity_blocks:
        lines.extend(block)
    lines.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(lines) + "\n"


class ParseDxfTests(unittest.TestCase):
    """The low-level DXF reader keeps the legacy dictionary shape."""

    def test_entities_have_type_and_data(self):
        entities = parse_dxf(DXF)
        types = [entity["type"] for entity in entities]
        self.assertIn("LINE", types)
        self.assertIn("CIRCLE", types)
        line = entities[types.index("LINE")]
        self.assertIn(("8", "WALL"), line["data"])

    def test_empty_text_parses_to_no_entities(self):
        self.assertEqual(parse_dxf(""), [])

    def test_polyline_vertices_are_merged(self):
        dxf = make_dxf(
            ["0", "POLYLINE", "8", "WALL", "70", "1"],
            ["0", "VERTEX", "8", "WALL", "10", "0", "20", "0"],
            ["0", "VERTEX", "8", "WALL", "10", "4", "20", "0"],
            ["0", "VERTEX", "8", "WALL", "10", "4", "20", "3"],
            ["0", "VERTEX", "8", "WALL", "10", "0", "20", "3"],
            ["0", "SEQEND"],
        )
        types = [entity["type"] for entity in parse_dxf(dxf)]
        self.assertEqual(types.count("POLYLINE"), 1)
        self.assertNotIn("VERTEX", types)
        self.assertNotIn("SEQEND", types)


class BoqTests(unittest.TestCase):
    """Bill-of-quantities totals for the bundled sample drawing."""

    def setUp(self):
        self.boq = boq_from_dxf(DXF)

    def test_line_count_and_total_length(self):
        self.assertEqual(self.boq["entity_counts"]["LINE"], 2)
        self.assertEqual(self.boq["lengths"]["LINE"], 22.0)

    def test_insert_blocks_counted_by_name(self):
        self.assertEqual(self.boq["entity_counts"]["INSERT:DOOR"], 2)
        self.assertEqual(self.boq["entity_counts"]["INSERT:WINDOW"], 1)
        self.assertEqual(self.boq["blocks"]["DOOR"], 2)

    def test_circle_circumference_and_area(self):
        self.assertAlmostEqual(
            self.boq["lengths"]["CIRCLE_circumference"],
            round(2 * math.pi * 2, 3),
        )
        self.assertAlmostEqual(
            self.boq["areas"]["CIRCLE"], round(math.pi * 4, 3)
        )

    def test_arc_length_and_sector_area(self):
        # Radius 3 swept through a quarter circle.
        self.assertAlmostEqual(
            self.boq["lengths"]["ARC"], round(3 * math.pi / 2, 3)
        )
        self.assertAlmostEqual(
            self.boq["areas"]["ARC"], round(0.5 * 9 * math.pi / 2, 3)
        )

    def test_closed_lwpolyline_perimeter_and_area(self):
        # The sample enclosure is a 4 by 3 rectangle.
        self.assertEqual(self.boq["lengths"]["LWPOLYLINE"], 14.0)
        self.assertEqual(self.boq["areas"]["LWPOLYLINE"], 12.0)

    def test_points_and_texts_are_collected(self):
        self.assertEqual(self.boq["entity_counts"]["POINT"], 2)
        self.assertIn("Kitchen 10x12 ft", self.boq["texts"])
        self.assertIn("Bedroom 12x10 ft", self.boq["texts"])

    def test_structural_records_are_not_counted(self):
        self.assertNotIn("SECTION", self.boq["entity_counts"])
        self.assertNotIn("EOF", self.boq["entity_counts"])

    def test_layers_break_down_counts_and_length(self):
        wall = self.boq["layers"]["WALL"]
        self.assertEqual(wall["count"], 2)
        self.assertEqual(wall["length"], 22.0)
        self.assertEqual(wall["entity_types"], {"LINE": 2})
        self.assertEqual(self.boq["layers"]["MARKER"]["count"], 2)

    def test_boq_line_items_have_quantities(self):
        items = {
            (item["item"], item["layer"]): item
            for item in self.boq["boq_items"]
        }
        linework = items[("Linework", "WALL")]
        self.assertEqual(linework["quantity"], 22.0)
        self.assertEqual(linework["count"], 2)
        doors = items[("Block insert: DOOR", "FURNITURE")]
        self.assertEqual(doors["quantity"], 2.0)
        self.assertEqual(doors["unit"], "nr")

    def test_open_polyline_has_length_but_no_area(self):
        dxf = make_dxf(
            [
                "0", "LWPOLYLINE", "8", "PATH", "90", "3", "70", "0",
                "10", "0", "20", "0",
                "10", "3", "20", "0",
                "10", "3", "20", "4",
            ]
        )
        boq = boq_from_dxf(dxf)
        self.assertEqual(boq["lengths"]["LWPOLYLINE"], 7.0)
        self.assertNotIn("LWPOLYLINE", boq["areas"])

    def test_old_style_polyline_geometry(self):
        dxf = make_dxf(
            ["0", "POLYLINE", "8", "WALL", "70", "1"],
            ["0", "VERTEX", "10", "0", "20", "0"],
            ["0", "VERTEX", "10", "4", "20", "0"],
            ["0", "VERTEX", "10", "4", "20", "3"],
            ["0", "VERTEX", "10", "0", "20", "3"],
            ["0", "SEQEND"],
        )
        boq = boq_from_dxf(dxf)
        self.assertEqual(boq["entity_counts"]["POLYLINE"], 1)
        self.assertEqual(boq["lengths"]["POLYLINE"], 14.0)
        self.assertEqual(boq["areas"]["POLYLINE"], 12.0)

    def test_mtext_chunks_are_joined(self):
        dxf = make_dxf(
            ["0", "MTEXT", "8", "LABEL", "3", "Kitchen 10x", "1", "12 ft"]
        )
        self.assertEqual(boq_from_dxf(dxf)["texts"], ["Kitchen 10x12 ft"])


class DimensionTests(unittest.TestCase):
    """Named dimension parsing, unit conversion and room geometry."""

    def test_basic_dimension(self):
        parsed = parse_dimensions("Bedroom: 12x10 ft")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["name"], "Bedroom")
        self.assertEqual(parsed[0]["w"], 12.0)
        self.assertEqual(parsed[0]["h"], 10.0)
        self.assertEqual(parsed[0]["unit"], "ft")

    def test_area_and_perimeter(self):
        parsed = parse_dimensions("Kitchen: 10x11 ft")[0]
        self.assertEqual(parsed["area"], 110.0)
        self.assertEqual(parsed["perimeter"], 42.0)

    def test_unit_conversion_to_metres(self):
        parsed = parse_dimensions("Hall: 10x10 ft")[0]
        self.assertAlmostEqual(parsed["width_m"], 3.048, places=3)
        self.assertAlmostEqual(parsed["area_m2"], 9.2903, places=3)

    def test_metric_and_millimetre_units(self):
        metric = parse_dimensions("Studio: 4x3 m")[0]
        self.assertEqual(metric["unit"], "m")
        self.assertEqual(metric["area_m2"], 12.0)
        millimetres = parse_dimensions("Bath: 3000x2000 mm")[0]
        self.assertEqual(millimetres["unit"], "mm")
        self.assertAlmostEqual(millimetres["width_m"], 3.0)

    def test_multi_word_room_names_are_normalised(self):
        parsed = parse_dimensions("living  ROOM: 15x12 ft")
        self.assertEqual(parsed[0]["name"], "Living Room")

    def test_lines_without_dimensions_are_ignored(self):
        parsed = parse_dimensions("Notes for the client\nKitchen: 10x11 ft")
        self.assertEqual([entry["name"] for entry in parsed], ["Kitchen"])

    def test_missing_unit_defaults_to_feet(self):
        parsed = parse_dimensions("Porch: 8x6")[0]
        self.assertEqual(parsed["unit"], "ft")


class AuditTests(unittest.TestCase):
    """Cross-source room checks, tolerance and severity."""

    def setUp(self):
        self.result = audit(DXF, PLAN)

    def test_sample_flags_only_the_kitchen(self):
        rooms = [flag["room"] for flag in self.result["mismatch_flags"]]
        self.assertEqual(rooms, ["Kitchen"])

    def test_kitchen_flag_details(self):
        flag = self.result["mismatch_flags"][0]
        self.assertEqual(flag["issue"], "dimension mismatch")
        self.assertIn((10.0, 11.0, "ft"), flag["values"])
        self.assertIn((10.0, 12.0, "ft"), flag["values"])
        # 110 versus 120 sq ft is about a 9 percent spread.
        self.assertEqual(flag["severity"], "moderate")
        self.assertAlmostEqual(flag["area_spread_percent"], 9.09, places=1)

    def test_rooms_and_total_area(self):
        self.assertEqual(self.result["rooms"]["Kitchen"]["area"], 110.0)
        self.assertEqual(self.result["rooms"]["Bedroom"]["area"], 120.0)
        self.assertEqual(self.result["rooms"]["Living Room"]["area"], 180.0)
        self.assertEqual(self.result["total_room_area"], 410.0)
        self.assertGreater(self.result["total_room_area_m2"], 0)
        self.assertGreater(self.result["total_room_perimeter_m"], 0)

    def test_matching_label_is_not_flagged(self):
        # Bedroom is 12x10 ft in both the plan and the drawing label.
        self.assertEqual(self.result["rooms"]["Bedroom"]["observations"], 2)

    def test_rotated_dimensions_agree(self):
        dxf = make_dxf(
            ["0", "TEXT", "8", "LABEL", "1", "Bedroom 10x12 ft"]
        )
        result = audit(dxf, "Bedroom: 12x10 ft")
        self.assertEqual(result["mismatch_flags"], [])

    def test_equivalent_units_agree(self):
        dxf = make_dxf(
            ["0", "TEXT", "8", "LABEL", "1", "Hall 3.048x3.048 m"]
        )
        result = audit(dxf, "Hall: 10x10 ft")
        self.assertEqual(result["mismatch_flags"], [])

    def test_tolerance_suppresses_small_differences(self):
        dxf = make_dxf(
            ["0", "TEXT", "8", "LABEL", "1", "Kitchen 10x11.1 ft"]
        )
        strict = audit(dxf, "Kitchen: 10x11 ft")
        self.assertEqual(len(strict["mismatch_flags"]), 1)
        relaxed = audit(dxf, "Kitchen: 10x11 ft", tolerance_m=0.05)
        self.assertEqual(relaxed["mismatch_flags"], [])

    def test_large_difference_is_major(self):
        dxf = make_dxf(
            ["0", "TEXT", "8", "LABEL", "1", "Kitchen 10x20 ft"]
        )
        result = audit(dxf, "Kitchen: 10x10 ft")
        self.assertEqual(result["mismatch_flags"][0]["severity"], "major")

    def test_audit_result_keeps_boq_fields(self):
        for key in (
            "entity_counts",
            "lengths",
            "areas",
            "texts",
            "rooms",
            "total_room_area",
            "mismatch_flags",
        ):
            self.assertIn(key, self.result)


class ReportTests(unittest.TestCase):
    """Plain-text and Markdown renderings of an audit result."""

    def setUp(self):
        self.result = audit(DXF, PLAN)

    def test_text_report_mentions_rooms_and_mismatch(self):
        report = format_text_report(self.result)
        self.assertIn("Kitchen", report)
        self.assertIn("dimension mismatch", report)
        self.assertIn("Bill of quantities", report)

    def test_markdown_report_has_tables(self):
        report = format_markdown_report(self.result)
        self.assertIn("# CAD / BOQ Audit Report", report)
        self.assertIn("| Room | Size | Area | Perimeter | Observations |", report)
        self.assertIn("Kitchen", report)

    def test_markdown_report_without_mismatches(self):
        result = audit(make_dxf(), "Kitchen: 10x11 ft")
        report = format_markdown_report(result)
        self.assertIn("No dimension mismatches found.", report)


if __name__ == "__main__":
    unittest.main()
