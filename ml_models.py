"""Local statistical models built only on the Python standard library.

Two small, transparent models live here:

* Robust outlier scoring for room dimensions and bill-of-quantities
  values.  Each value is compared with the median of its group using
  the median absolute deviation (MAD), giving a modified z-score.
  Medians and MAD resist the very outliers being looked for, unlike a
  mean and standard deviation, which a single wild value can drag.
* A multiple linear regression for construction cost, fitted from
  scratch by solving the normal equations with Gaussian elimination
  (features are standardised internally for numerical stability, then
  coefficients are converted back to original units).  It is trained
  on bundled synthetic historical-style records generated below with a
  fixed seed, so results are identical on every run and machine.

Nothing here needs a third-party package, a network call, or a model
file on disk.
"""

import math
import random
import statistics


DEFAULT_ANOMALY_THRESHOLD = 3.5
MIN_GROUP_SIZE = 4

FEATURES = ["area_sqft", "rooms", "floors", "bathrooms", "quality"]

# Model columns: the five inputs plus two interaction terms, because a
# finish upgrade or an extra floor costs more on a larger building --
# those effects scale with area rather than adding a flat amount.
MODEL_FEATURES = FEATURES + ["area_x_quality", "area_x_extra_floors"]

# Finish labels accepted in place of a numeric quality level (1-5).
QUALITY_LABELS = {
    "economy": 1.0,
    "basic": 2.0,
    "standard": 3.0,
    "premium": 4.0,
    "luxury": 5.0,
}

FEATURE_RANGES = {
    "area_sqft": (100.0, 50000.0),
    "rooms": (1.0, 30.0),
    "floors": (1.0, 20.0),
    "bathrooms": (0.0, 20.0),
    "quality": (1.0, 5.0),
}

FEATURE_DEFAULTS = {
    "rooms": 3.0,
    "floors": 1.0,
    "bathrooms": 2.0,
    "quality": 3.0,
}


# ---------------------------------------------------------------------------
# Robust outlier scoring (median / MAD modified z-score)
# ---------------------------------------------------------------------------

def _median(values):
    return statistics.median(values)


def _mad(values, median):
    """Median absolute deviation from ``median``."""
    return statistics.median([abs(value - median) for value in values])


def robust_zscores(values):
    """Modified z-scores: ``0.6745 * (x - median) / MAD`` per value.

    The 0.6745 factor scales MAD so the score is comparable to a
    standard-deviation z-score for roughly normal data.  When MAD is
    zero (more than half the values identical), the mean absolute
    deviation is used as the scale instead; if every value is
    identical, all scores are zero.
    """
    values = [float(value) for value in values]
    if not values:
        return []
    median = _median(values)
    scale = _mad(values, median)
    if scale == 0:
        scale = sum(abs(value - median) for value in values) / len(values)
    if scale == 0:
        return [0.0 for _ in values]
    return [0.6745 * (value - median) / scale for value in values]


def score_items(items, threshold=DEFAULT_ANOMALY_THRESHOLD):
    """Score ``items`` for outliers, grouped by their ``metric``.

    Each item is a dict with ``name`` and numeric ``value`` plus
    optional ``metric`` (default ``"value"``) and ``unit``.  Values are
    only compared within the same metric, and groups smaller than
    :data:`MIN_GROUP_SIZE` are scored as zero because a median/MAD
    from two or three points cannot support an outlier call.

    Returns one dict per item (input order) with the score, the group
    median/MAD, an ``is_anomaly`` flag and a human-readable reason.
    """
    if not 0.5 <= float(threshold) <= 20:
        raise ValueError("threshold must be between 0.5 and 20")
    threshold = float(threshold)

    groups = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("each item must be an object")
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("each item needs a name")
        try:
            value = float(item["value"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("each item needs a numeric value")
        if not math.isfinite(value):
            raise ValueError("item values must be finite")
        metric = str(item.get("metric", "value")).strip() or "value"
        unit = str(item.get("unit", "")).strip()
        groups.setdefault(metric, []).append(
            {"index": index, "name": name, "value": value,
             "metric": metric, "unit": unit}
        )

    scored = [None] * len(items)
    for metric, group in groups.items():
        values = [entry["value"] for entry in group]
        median = _median(values)
        mad = _mad(values, median)
        enough = len(group) >= MIN_GROUP_SIZE
        zscores = robust_zscores(values) if enough else [0.0] * len(group)
        for entry, zscore in zip(group, zscores):
            is_anomaly = enough and abs(zscore) >= threshold
            if not enough:
                reason = (
                    f"only {len(group)} {metric} value(s); at least "
                    f"{MIN_GROUP_SIZE} are needed to judge outliers"
                )
            elif is_anomaly:
                direction = "above" if zscore > 0 else "below"
                reason = (
                    f"{metric} {entry['value']:g} is {direction} the group "
                    f"median {median:g} with modified z-score "
                    f"{zscore:.2f} (MAD {mad:g}, threshold {threshold:g})"
                )
            else:
                reason = (
                    f"{metric} {entry['value']:g} is within the normal "
                    f"spread around median {median:g} "
                    f"(modified z-score {zscore:.2f})"
                )
            scored[entry["index"]] = {
                "name": entry["name"],
                "metric": metric,
                "value": round(entry["value"], 4),
                "unit": entry["unit"],
                "score": round(abs(zscore), 4),
                "robust_z": round(zscore, 4),
                "median": round(median, 4),
                "mad": round(mad, 4),
                "group_size": len(group),
                "threshold": threshold,
                "is_anomaly": bool(is_anomaly),
                "reason": reason,
            }
    return scored


def detect_anomalies(items, threshold=DEFAULT_ANOMALY_THRESHOLD):
    """Return only the flagged outliers from :func:`score_items`."""
    return [entry for entry in score_items(items, threshold)
            if entry["is_anomaly"]]


def anomalies_from_audit(result, threshold=DEFAULT_ANOMALY_THRESHOLD):
    """Flag outlying room sizes and BOQ quantities in an audit result.

    Room floor areas (m2), perimeters (m) and aspect ratios are each
    scored as their own group; BOQ line quantities are grouped by
    unit so lengths are never compared with counts or areas.
    """
    items = []
    for name, room in (result.get("rooms") or {}).items():
        if room.get("area_m2") is not None:
            items.append({"name": name, "metric": "room_area",
                          "value": room["area_m2"], "unit": "m2"})
        if room.get("perimeter_m") is not None:
            items.append({"name": name, "metric": "room_perimeter",
                          "value": room["perimeter_m"], "unit": "m"})
        width_m = room.get("width_m") or 0
        height_m = room.get("height_m") or 0
        if width_m > 0 and height_m > 0:
            items.append({
                "name": name,
                "metric": "room_aspect_ratio",
                "value": max(width_m, height_m) / min(width_m, height_m),
                "unit": "ratio",
            })
    for line in result.get("boq_items") or []:
        items.append({
            "name": line.get("item", "BOQ item"),
            "metric": "boq_quantity_" + str(line.get("unit", "units")),
            "value": line.get("quantity", 0),
            "unit": line.get("unit", ""),
        })
    scored = score_items(items, threshold)
    return [entry for entry in scored if entry["is_anomaly"]]


def anomalies_from_payload(payload):
    """Build anomaly results from a ``POST /api/anomalies`` body.

    Accepts ``items`` (name/value/metric/unit objects), a bare
    ``values`` list of numbers, ``plan_dimensions`` (name/width/height
    objects, scored by floor area), or ``boq_items`` as returned by an
    audit.  An optional ``threshold`` overrides the default.
    """
    if not isinstance(payload, dict):
        raise ValueError("JSON body must be an object")
    threshold = payload.get("threshold", DEFAULT_ANOMALY_THRESHOLD)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        raise ValueError("threshold must be numeric")

    if payload.get("items") is not None:
        items = payload["items"]
        if not isinstance(items, list) or not items:
            raise ValueError("items must be a non-empty list")
    elif payload.get("values") is not None:
        values = payload["values"]
        if not isinstance(values, list) or not values:
            raise ValueError("values must be a non-empty list")
        metric = str(payload.get("metric", "value")).strip() or "value"
        items = [
            {"name": f"item_{index + 1}", "value": value, "metric": metric,
             "unit": payload.get("unit", "")}
            for index, value in enumerate(values)
        ]
    elif payload.get("plan_dimensions") is not None:
        dimensions = payload["plan_dimensions"]
        if not isinstance(dimensions, list) or not dimensions:
            raise ValueError("plan_dimensions must be a non-empty list")
        items = []
        for entry in dimensions:
            if not isinstance(entry, dict):
                raise ValueError("each plan dimension must be an object")
            try:
                area = float(entry["width"]) * float(entry["height"])
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    "each plan dimension needs numeric width and height")
            items.append({
                "name": entry.get("name", ""),
                "metric": "room_area",
                "value": area,
                "unit": "sq " + str(entry.get("unit", "ft")),
            })
    elif payload.get("boq_items") is not None:
        lines = payload["boq_items"]
        if not isinstance(lines, list) or not lines:
            raise ValueError("boq_items must be a non-empty list")
        items = [
            {"name": line.get("item", "") if isinstance(line, dict) else "",
             "metric": "boq_quantity_"
             + str(line.get("unit", "units") if isinstance(line, dict)
                   else "units"),
             "value": line.get("quantity") if isinstance(line, dict) else None,
             "unit": line.get("unit", "") if isinstance(line, dict) else ""}
            for line in lines
        ]
    else:
        raise ValueError(
            "supply items, values, plan_dimensions, or boq_items")

    scored = score_items(items, threshold)
    anomalies = [entry for entry in scored if entry["is_anomaly"]]
    return {
        "threshold": threshold,
        "count": len(scored),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
        "scored": scored,
    }


# ---------------------------------------------------------------------------
# Multiple linear regression via the normal equations
# ---------------------------------------------------------------------------

def _solve_linear_system(matrix, vector):
    """Solve ``matrix @ x = vector`` by Gaussian elimination.

    Partial pivoting keeps the elimination stable.  Raises
    ``ValueError`` for a singular system.
    """
    size = len(vector)
    rows = [list(matrix[i]) + [vector[i]] for i in range(size)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda r: abs(rows[r][column]))
        if abs(rows[pivot][column]) < 1e-12:
            raise ValueError("feature matrix is singular; cannot fit")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        divisor = rows[column][column]
        for row in range(size):
            if row == column:
                continue
            factor = rows[row][column] / divisor
            if factor:
                for col in range(column, size + 1):
                    rows[row][col] -= factor * rows[column][col]
    return [rows[i][size] / rows[i][i] for i in range(size)]


def regression_metrics(actual, predicted):
    """R-squared, mean absolute error and root mean squared error."""
    count = len(actual)
    if count == 0 or count != len(predicted):
        raise ValueError("actual and predicted must be non-empty and equal")
    mean_actual = sum(actual) / count
    ss_total = sum((value - mean_actual) ** 2 for value in actual)
    ss_residual = sum(
        (a - p) ** 2 for a, p in zip(actual, predicted))
    mae = sum(abs(a - p) for a, p in zip(actual, predicted)) / count
    r2 = 1.0 - ss_residual / ss_total if ss_total > 0 else 0.0
    return {
        "r2": round(r2, 4),
        "mae": round(mae, 2),
        "rmse": round(math.sqrt(ss_residual / count), 2),
        "records": count,
    }


class LinearRegression:
    """Ordinary least squares fitted from scratch.

    Features are centred and scaled before the normal equations are
    solved (with a tiny ridge term for stability), then coefficients
    are converted back so ``coefficients_`` are in original units:
    raising feature ``j`` by one unit changes the prediction by
    ``coefficients_[j]``, other features held fixed.
    """

    def __init__(self, ridge=1e-8):
        self.ridge = ridge
        self.coefficients_ = []
        self.intercept_ = 0.0
        self.feature_names_ = []

    def fit(self, features, targets, feature_names=None):
        rows = [[float(value) for value in row] for row in features]
        targets = [float(value) for value in targets]
        if not rows or len(rows) != len(targets):
            raise ValueError("features and targets must match and be non-empty")
        width = len(rows[0])
        if width == 0 or any(len(row) != width for row in rows):
            raise ValueError("every feature row must have the same width")
        if len(rows) <= width:
            raise ValueError("need more records than features to fit")

        means = [sum(row[j] for row in rows) / len(rows)
                 for j in range(width)]
        scales = []
        for j in range(width):
            variance = sum((row[j] - means[j]) ** 2 for row in rows) / len(rows)
            scales.append(math.sqrt(variance) or 1.0)
        target_mean = sum(targets) / len(targets)

        # Normal equations on standardised features: (Z^T Z + ridge I) b = Z^T y_c
        gram = [[0.0] * width for _ in range(width)]
        rhs = [0.0] * width
        for row, target in zip(rows, targets):
            standardised = [(row[j] - means[j]) / scales[j]
                            for j in range(width)]
            centred_target = target - target_mean
            for i in range(width):
                rhs[i] += standardised[i] * centred_target
                for j in range(width):
                    gram[i][j] += standardised[i] * standardised[j]
        for i in range(width):
            gram[i][i] += self.ridge

        standardised_coefs = _solve_linear_system(gram, rhs)
        self.coefficients_ = [
            standardised_coefs[j] / scales[j] for j in range(width)
        ]
        self.intercept_ = target_mean - sum(
            self.coefficients_[j] * means[j] for j in range(width))
        self.feature_names_ = list(
            feature_names or [f"x{j + 1}" for j in range(width)])
        return self

    def predict_one(self, row):
        if len(row) != len(self.coefficients_):
            raise ValueError("feature row has the wrong width")
        return self.intercept_ + sum(
            coef * float(value)
            for coef, value in zip(self.coefficients_, row))

    def predict(self, features):
        return [self.predict_one(row) for row in features]

    def metrics(self, features, targets):
        return regression_metrics(
            [float(value) for value in targets], self.predict(features))


# ---------------------------------------------------------------------------
# Bundled synthetic historical-style cost records and prediction
# ---------------------------------------------------------------------------

def historical_cost_records(count=120, seed=42):
    """Deterministic synthetic past-project records for training.

    Each record follows a plausible estimating rule of thumb -- a base
    rate per square foot that rises with finish quality and extra
    floors, plus fixed allowances per room and bathroom -- with a few
    percent of noise.  These are illustrative stand-ins for a firm's
    own completed-project history, not market quotations.
    """
    rng = random.Random(seed)
    records = []
    for _ in range(count):
        area = round(rng.uniform(450, 5200))
        rooms = max(1, min(10, round(area / rng.uniform(320, 520))))
        floors = rng.choice([1, 1, 1, 2, 2, 2, 3, 4])
        bathrooms = max(1, min(6, round(rooms * rng.uniform(0.35, 0.7))))
        quality = rng.choice([1, 2, 2, 3, 3, 3, 4, 4, 5])
        rate = 1250 + 230 * quality + 110 * (floors - 1)
        cost = (
            area * rate
            + rooms * 42000
            + bathrooms * 88000
            + 180000
        )
        cost *= rng.gauss(1.0, 0.035)
        records.append({
            "area_sqft": float(area),
            "rooms": float(rooms),
            "floors": float(floors),
            "bathrooms": float(bathrooms),
            "quality": float(quality),
            "total_cost": round(cost, 2),
        })
    return records


def _model_row(values):
    """Expand base inputs into model columns (adds interaction terms)."""
    return [values[name] for name in FEATURES] + [
        values["area_sqft"] * values["quality"],
        values["area_sqft"] * (values["floors"] - 1.0),
    ]


_MODEL_CACHE = None


def trained_cost_model():
    """Fit (once, then cache) the cost model on a train/holdout split.

    Every fifth record is held out, so the reported holdout metrics
    come from records the fit never saw.
    """
    global _MODEL_CACHE
    if _MODEL_CACHE is not None:
        return _MODEL_CACHE
    records = historical_cost_records()
    train = [record for index, record in enumerate(records)
             if index % 5 != 4]
    holdout = [record for index, record in enumerate(records)
               if index % 5 == 4]

    def matrix(rows):
        return [_model_row(row) for row in rows]

    def targets(rows):
        return [row["total_cost"] for row in rows]

    model = LinearRegression().fit(matrix(train), targets(train), MODEL_FEATURES)
    _MODEL_CACHE = {
        "model": model,
        "training_records": len(train),
        "holdout_records": len(holdout),
        "metrics": {
            "train": model.metrics(matrix(train), targets(train)),
            "holdout": model.metrics(matrix(holdout), targets(holdout)),
        },
    }
    return _MODEL_CACHE


def _feature_value(payload, name):
    """Read one feature from a request payload, honouring aliases."""
    aliases = {
        "area_sqft": ("area_sqft", "area", "total_area_sqft", "built_up_area_sqft"),
        "rooms": ("rooms", "room_count", "bedrooms"),
        "floors": ("floors", "floor_count", "storeys", "stories"),
        "bathrooms": ("bathrooms", "bathroom_count", "baths"),
        "quality": ("quality", "finish_level", "finish", "quality_level"),
    }
    raw = None
    for key in aliases[name]:
        if payload.get(key) is not None:
            raw = payload[key]
            break
    if raw is None:
        if name in FEATURE_DEFAULTS:
            return FEATURE_DEFAULTS[name]
        raise ValueError("area_sqft is required")
    if name == "quality" and isinstance(raw, str):
        label = raw.strip().lower()
        if label not in QUALITY_LABELS:
            raise ValueError(
                "quality must be 1-5 or one of: "
                + ", ".join(sorted(QUALITY_LABELS)))
        return QUALITY_LABELS[label]
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be numeric")
    low, high = FEATURE_RANGES[name]
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}")
    return value


def predict_cost(payload):
    """Predict total construction cost (INR) from project features.

    ``payload`` needs ``area_sqft`` (aliases ``area`` etc. accepted);
    ``rooms``, ``floors``, ``bathrooms`` and ``quality`` (1-5, or a
    finish label such as ``"premium"``) fall back to documented
    defaults.  The reply carries the prediction, cost per square
    foot, the exact inputs used, model coefficients in original units
    and train/holdout metrics.
    """
    if not isinstance(payload, dict):
        raise ValueError("JSON body must be an object")
    inputs = {name: _feature_value(payload, name) for name in FEATURES}
    bundle = trained_cost_model()
    model = bundle["model"]
    predicted = model.predict_one(_model_row(inputs))
    predicted = max(predicted, 0.0)
    coefficients = {"intercept": round(model.intercept_, 2)}
    for name, coef in zip(MODEL_FEATURES, model.coefficients_):
        coefficients[name] = round(coef, 2)
    return {
        "predicted_cost": round(predicted, 2),
        "predicted_cost_per_sqft": round(predicted / inputs["area_sqft"], 2),
        "currency": "INR",
        "features_used": list(MODEL_FEATURES),
        "inputs": inputs,
        "coefficients": coefficients,
        "model": {
            "type": "linear_regression_normal_equations",
            "training_data": "bundled synthetic historical-style records",
            "training_records": bundle["training_records"],
            "holdout_records": bundle["holdout_records"],
            "metrics": bundle["metrics"],
        },
        "note": (
            "Estimate from synthetic training data for early budgeting; "
            "replace the bundled records with completed-project history "
            "before quoting a client."
        ),
    }
