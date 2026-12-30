"""Clone-and-run web server for the CAD / BOQ auditor.

Serves ``dashboard.html`` plus a JSON API using only the Python
standard library:

    python3 app.py                 # http://127.0.0.1:8000
    PORT=8080 python3 app.py

``POST /api/audit`` accepts real input as JSON: ``dxf_text`` (the text
of an ASCII DXF file) and either ``plan_text`` (lines such as
``Kitchen: 10x11 ft``) or ``plan_dimensions`` (a list of objects with
``name``, ``width``, ``height`` and optional ``unit``).  The audit
response also carries ``anomaly_flags``: room/BOQ values that look like
statistical outliers.  Two further endpoints expose the local models
in ``ml_models.py`` directly: ``POST /api/anomalies`` scores supplied
values, and ``POST /api/predict-cost`` estimates construction cost
from area, rooms, floors, bathrooms and finish quality.
"""

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from auditor import audit
from ml_models import anomalies_from_audit, anomalies_from_payload, predict_cost

BASE_DIR = Path(__file__).resolve().parent
DASHBOARD = BASE_DIR / "dashboard.html"
SAMPLE_DXF = BASE_DIR / "sample.dxf"
SAMPLE_PLAN = BASE_DIR / "floor_plan.txt"
LOGGER = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(message)s")
MAX_BODY_BYTES = 2 * 1024 * 1024

LIVE_PANEL = """
<section id="live-api-panel" style="max-width:1100px;margin:24px auto;padding:20px;
  border:1px solid #1d4ed8;border-radius:14px;background:#eff6ff;color:#172554;
  font-family:system-ui,sans-serif">
  <h2 style="margin:0 0 8px">Live audit</h2>
  <p style="margin:0 0 14px">Paste ASCII DXF text and plan dimensions, or keep
  the bundled sample and press Audit.</p>
  <label style="display:block;font-weight:600;margin-bottom:6px">DXF text</label>
  <textarea id="live-dxf" rows="7" style="width:100%;box-sizing:border-box;padding:10px;
    border:1px solid #93c5fd;border-radius:8px;font-family:monospace"></textarea>
  <label style="display:block;font-weight:600;margin:14px 0 6px">Plan dimensions</label>
  <textarea id="live-plan" rows="4" style="width:100%;box-sizing:border-box;padding:10px;
    border:1px solid #93c5fd;border-radius:8px;font-family:monospace"></textarea>
  <button id="live-audit" type="button" style="margin-top:14px;padding:11px 18px;border:0;
    border-radius:8px;background:#1d4ed8;color:white;cursor:pointer">Audit</button>
  <pre id="live-output" style="white-space:pre-wrap;margin:16px 0 0;padding:14px;
    border-radius:8px;background:#172554;color:#dbeafe;min-height:54px">Loading sample...</pre>
</section>
<script>
async function loadSample() {
  const output = document.getElementById("live-output");
  try {
    const response = await fetch("/api/sample");
    const data = await response.json();
    document.getElementById("live-dxf").value = data.dxf_text;
    document.getElementById("live-plan").value = data.plan_text;
    output.textContent = "Sample loaded. Press Audit.";
  } catch (error) {
    output.textContent = "Could not load sample: " + error.message;
  }
}
document.getElementById("live-audit").addEventListener("click", async () => {
  const output = document.getElementById("live-output");
  output.textContent = "Auditing...";
  try {
    const response = await fetch("/api/audit", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        dxf_text: document.getElementById("live-dxf").value,
        plan_text: document.getElementById("live-plan").value
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    const flags = data.mismatch_flags || [];
    const anomalies = data.anomaly_flags || [];
    output.textContent = "Entities: " + JSON.stringify(data.entity_counts) +
      "\\nRooms: " + JSON.stringify(data.rooms || {}) +
      "\\nMismatch flags: " + flags.length +
      (flags.length ? "\\n" + JSON.stringify(flags, null, 2) : "") +
      "\\nAnomaly flags: " + anomalies.length +
      (anomalies.length ? "\\n" + JSON.stringify(anomalies, null, 2) : "");
  } catch (error) {
    output.textContent = "Error: " + error.message;
  }
});
loadSample();
</script>
"""


def plan_dimensions_to_text(dimensions):
    """Convert structured plan dimensions into the parser's text form."""
    if not isinstance(dimensions, list) or not dimensions:
        raise ValueError("plan_dimensions must be a non-empty list")
    lines = []
    for item in dimensions:
        if not isinstance(item, dict):
            raise ValueError("each plan dimension must be an object")
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("each plan dimension needs a name")
        try:
            width = float(item["width"])
            height = float(item["height"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("each plan dimension needs numeric width and height")
        if width <= 0 or height <= 0:
            raise ValueError("plan dimension width and height must be positive")
        unit = str(item.get("unit", "ft")).strip() or "ft"
        lines.append(f"{name}: {width:g}x{height:g} {unit}")
    return "\n".join(lines)


def audit_with_anomalies(dxf_text, plan_text, tolerance_m=0.01,
                         anomaly_threshold=None):
    """Run the audit and attach robust outlier flags for its values."""
    result = audit(dxf_text, plan_text, tolerance_m=tolerance_m)
    if anomaly_threshold is None:
        result["anomaly_flags"] = anomalies_from_audit(result)
    else:
        result["anomaly_flags"] = anomalies_from_audit(
            result, threshold=anomaly_threshold)
    return result


def read_sample():
    return (
        SAMPLE_DXF.read_text(encoding="utf-8", errors="replace"),
        SAMPLE_PLAN.read_text(encoding="utf-8", errors="replace"),
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "CadBoqAuditor/1.0"

    def log_message(self, format, *args):  # noqa: A002
        LOGGER.info(json.dumps({"event": "http", "client": self.client_address[0], "message": format % args}))

    def _send(self, status, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, payload):
        self._send(
            status,
            json.dumps(payload, default=str),
            "application/json; charset=utf-8",
        )

    def _send_dashboard(self):
        try:
            html = DASHBOARD.read_text(encoding="utf-8")
        except OSError:
            self._send_json(500, {"error": "dashboard.html is missing"})
            return
        if "</body>" in html:
            html = html.replace("</body>", LIVE_PANEL + "</body>", 1)
        else:
            html += LIVE_PANEL
        self._send(200, html, "text/html; charset=utf-8")

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("request body is too large")
        raw = self.rfile.read(length) if length else b"{}"
        if not raw.strip():
            return {}
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        return payload

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            LOGGER.exception(json.dumps({"event": "unhandled_error"}))
            try:
                self._send_json(500, {"error": "internal server error"})
            except Exception:
                pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/dashboard.html"):
            self._send_dashboard()
        elif path in ("/health", "/api/health"):
            self._send_json(
                200, {"status": "ok", "service": "cad-boq-auditor"}
            )
        elif path == "/api/sample":
            try:
                dxf_text, plan_text = read_sample()
            except OSError as error:
                self._send_json(500, {"error": str(error)})
                return
            self._send_json(
                200,
                {
                    "dxf_text": dxf_text,
                    "plan_text": plan_text,
                    "audit": audit_with_anomalies(dxf_text, plan_text),
                },
            )
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/audit", "/api/anomalies", "/api/predict-cost"):
            self._send_json(404, {"error": "not found"})
            return
        try:
            payload = self._read_json()
            if path == "/api/anomalies":
                self._send_json(200, anomalies_from_payload(payload))
                return
            if path == "/api/predict-cost":
                self._send_json(200, predict_cost(payload))
                return
            dxf_text = payload.get("dxf_text", payload.get("dxf", ""))
            plan_text = payload.get("plan_text", payload.get("plan", ""))
            if payload.get("plan_dimensions") is not None:
                plan_text = plan_dimensions_to_text(payload["plan_dimensions"])
            if payload.get("use_sample"):
                sample_dxf, sample_plan = read_sample()
                dxf_text = dxf_text or sample_dxf
                plan_text = plan_text or sample_plan
            if not isinstance(dxf_text, str) or not dxf_text.strip():
                raise ValueError("dxf_text must be a non-empty string")
            if not isinstance(plan_text, str) or not plan_text.strip():
                raise ValueError(
                    "plan_text or plan_dimensions must be supplied"
                )
            tolerance = float(payload.get("tolerance_m", 0.01))
            if not 0 <= tolerance <= 1:
                raise ValueError("tolerance_m must be between 0 and 1")
            anomaly_threshold = payload.get("anomaly_threshold")
            if anomaly_threshold is not None:
                anomaly_threshold = float(anomaly_threshold)
                if not 0.5 <= anomaly_threshold <= 20:
                    raise ValueError(
                        "anomaly_threshold must be between 0.5 and 20")
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})
            return
        self._send_json(
            200,
            audit_with_anomalies(
                dxf_text, plan_text, tolerance_m=tolerance,
                anomaly_threshold=anomaly_threshold),
        )

def create_server(host="127.0.0.1", port=8000):
    """Create the HTTP server without starting it (used by tests)."""
    return ThreadingHTTPServer((host, port), Handler)


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = create_server(host, port)
    print(f"Serving http://{host}:{port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
