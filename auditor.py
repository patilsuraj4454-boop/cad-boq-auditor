"""2D CAD / blueprint quantity (BOQ) and dimension-mismatch auditor.

This module is the public entry point.  It re-exports the four core
functions so existing callers keep working unchanged:

* ``parse_dxf(text)`` - DXF text to a list of entity dictionaries,
* ``boq_from_dxf(text)`` - entity counts, lengths, areas, labels,
  layers and bill-of-quantities line items for one drawing,
* ``parse_dimensions(text)`` - named room dimensions from free text,
* ``audit(dxf_text, plan_text)`` - the BOQ plus room areas and flags
  for rooms whose dimensions disagree between the two sources.

Run it from the command line with a DXF file and a floor-plan text
file.  Output is JSON by default, or a readable report with
``--format text`` / ``--format markdown``::

    python3 auditor.py sample.dxf floor_plan.txt
    python3 auditor.py --format markdown sample.dxf floor_plan.txt
"""

import argparse
import json
import sys

from audit_engine import DEFAULT_TOLERANCE_M, audit
from boq import boq_from_dxf
from dimensions import parse_dimensions
from dxf_parser import parse_dxf
from report import format_markdown_report, format_text_report


__all__ = [
    "parse_dxf",
    "boq_from_dxf",
    "parse_dimensions",
    "audit",
    "format_text_report",
    "format_markdown_report",
    "main",
]


def _read_file(path):
    """Read a text file, tolerating stray non-UTF-8 bytes in drawings."""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def build_argument_parser():
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Parse an ASCII DXF drawing, build a bill of quantities, "
            "and flag room dimensions that disagree with the floor plan."
        )
    )
    parser.add_argument(
        "dxf",
        nargs="?",
        default="sample.dxf",
        help="ASCII DXF file to audit (default: sample.dxf)",
    )
    parser.add_argument(
        "plan",
        nargs="?",
        default="floor_plan.txt",
        help="floor-plan dimension text file (default: floor_plan.txt)",
    )
    parser.add_argument(
        "--format",
        choices=["json", "text", "markdown"],
        default="json",
        help="output format (default: json)",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE_M,
        metavar="METRES",
        help=(
            "side agreement tolerance in metres before a room is "
            "flagged (default: %(default)s)"
        ),
    )
    return parser


def main(argv=None):
    """Command-line entry point.  Returns a process exit code."""
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        dxf_text = _read_file(args.dxf)
        plan_text = _read_file(args.plan)
    except OSError as error:
        print("error: " + str(error), file=sys.stderr)
        return 1

    result = audit(dxf_text, plan_text, tolerance_m=args.tolerance)
    if args.format == "text":
        sys.stdout.write(format_text_report(result))
    elif args.format == "markdown":
        sys.stdout.write(format_markdown_report(result))
    else:
        print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
