"""Cross-checking room dimensions between the drawing and the plan.

The audit merges two dimension sources: the floor-plan text supplied by
the caller and the labels found inside the DXF drawing.  Dimensions for
the same room are grouped, the first observation becomes the room's
canonical size, and any room whose observations disagree by more than
the tolerance is flagged with a severity rating.
"""

import collections

from boq import boq_from_dxf
from dimensions import parse_dimension_objects, side_difference_m
from models import MismatchFlag


# Default agreement tolerance: sides must match within one centimetre
# once both are converted to metres.
DEFAULT_TOLERANCE_M = 0.01


def severity_for_spread(area_spread_percent):
    """Rate a mismatch by how far apart the stated areas are.

    Under 2 percent is a rounding-level ``minor`` difference, under 10
    percent is ``moderate``, and anything larger is ``major``.
    """
    if area_spread_percent < 2.0:
        return "minor"
    if area_spread_percent < 10.0:
        return "moderate"
    return "major"


def _check_room(name, observations, tolerance_m):
    """Return a MismatchFlag for one room, or ``None`` if it agrees."""
    if len(observations) < 2:
        return None
    max_difference = 0.0
    for index in range(len(observations)):
        for other in range(index + 1, len(observations)):
            difference = side_difference_m(
                observations[index], observations[other]
            )
            max_difference = max(max_difference, difference)
    if max_difference <= tolerance_m:
        return None

    areas_m2 = [observation.area_m2 for observation in observations]
    smallest = min(areas_m2)
    if smallest > 0:
        spread_percent = (max(areas_m2) - smallest) / smallest * 100.0
    else:
        spread_percent = 0.0
    values = sorted(
        {(obs.width, obs.height, obs.unit) for obs in observations}
    )
    return MismatchFlag(
        room=name,
        values=values,
        severity=severity_for_spread(spread_percent),
        area_spread_percent=spread_percent,
        max_side_difference_m=max_difference,
        observations=len(observations),
    )


def audit(dxf_text, plan_text, tolerance_m=DEFAULT_TOLERANCE_M):
    """Audit DXF ``dxf_text`` against floor-plan ``plan_text``.

    Returns the bill of quantities from :func:`boq.boq_from_dxf` plus:

    * ``rooms`` - canonical dimension per room (first observation wins,
      so plan text takes precedence over drawing labels), including
      area, perimeter and the number of observations seen,
    * ``total_room_area`` - summed room areas in their stated units,
    * ``total_room_area_m2`` and ``total_room_perimeter_m`` - the same
      totals converted to metric,
    * ``mismatch_flags`` - rooms whose dimensions disagree beyond
      ``tolerance_m`` metres, each with a severity rating.
    """
    result = boq_from_dxf(dxf_text)

    observations = parse_dimension_objects(plan_text)
    label_text = "\n".join(result["texts"])
    observations.extend(parse_dimension_objects(label_text))

    grouped = collections.OrderedDict()
    for observation in observations:
        grouped.setdefault(observation.name, []).append(observation)

    rooms = {}
    flags = []
    for name, room_observations in grouped.items():
        canonical = room_observations[0].to_dict()
        canonical["observations"] = len(room_observations)
        canonical["sources"] = [obs.source for obs in room_observations]
        rooms[name] = canonical
        flag = _check_room(name, room_observations, tolerance_m)
        if flag is not None:
            flags.append(flag.to_dict())

    result["rooms"] = rooms
    result["total_room_area"] = round(
        sum(room["area"] for room in rooms.values()), 3
    )
    result["total_room_area_m2"] = round(
        sum(room["area_m2"] for room in rooms.values()), 4
    )
    result["total_room_perimeter_m"] = round(
        sum(room["perimeter_m"] for room in rooms.values()), 4
    )
    result["mismatch_flags"] = flags
    result["tolerance_m"] = tolerance_m
    return result
