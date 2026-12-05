"""BBC Weather adapter: fail-closed reads of one city forecast page."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List
from benchmarks import contracts as contracts_module
from urllib.parse import urlsplit

APPROVED_ORIGIN = "https://www.bbc.com"

HOME_PATH = "/"
HOME_URL = APPROVED_ORIGIN + HOME_PATH

# City key -> (BBC location id, heading label).
CITIES = {
    "london": ("2643743", "London"),
    "new-york": ("5128581", "New York"),
    "tokyo": ("1850147", "Tokyo"),
    "sydney": ("2147714", "Sydney"),
    "paris": ("2988507", "Paris"),
}
WEATHER_PATH_RE = re.compile(r"^/weather/\d+/?$")

STAGES_SUFFIX = ".stages.json"

READ_TIMEOUT_MS = 8000
MAX_TEMPS = 12

SEL_H1 = "h1"
SEL_TEMP = ".wr-value--temperature"

WEATHER_FILL_TARGETS: tuple = ()
WEATHER_CLICK_TARGETS: tuple = ()


class UnapprovedURLError(ValueError):
    """A navigation target fell outside the approved weather pages."""


def assert_approved_url(url: str) -> str:
    """Fail closed unless the URL is home or a city weather page."""
    match = re.match(r"^(https://[^/]+)(/[^?#]*)?", url or "")
    if not match or match.group(1) != APPROVED_ORIGIN:
        raise UnapprovedURLError(
            f"refusing navigation outside {APPROVED_ORIGIN}: {url!r}")
    path = match.group(2) or "/"
    if path == HOME_PATH or WEATHER_PATH_RE.match(path):
        return url
    raise UnapprovedURLError(
        f"refusing unapproved BBC Weather path: {url!r}")


def city_url(city: str) -> str:
    """Deterministic weather URL for a validated city key."""
    entry = CITIES.get((city or "").strip().lower())
    if entry is None:
        raise ValueError(
            f"refusing city outside {sorted(CITIES)}: {city!r}")
    return f"{APPROVED_ORIGIN}/weather/{entry[0]}"


def utcnow() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_weather_state(page: Any) -> Dict[str, Any]:
    """Forecast identity: city heading plus recorded temperatures."""
    try:
        url = page.url
    except Exception:  # noqa: BLE001 — duck-typed property
        url = ""
    try:
        heading = (page.locator(SEL_H1).first.text_content(
            timeout=READ_TIMEOUT_MS) or "").strip()
    except Exception:  # noqa: BLE001 — missing heading reads empty
        heading = ""
    temps: List[str] = []
    try:
        items = page.locator(SEL_TEMP)
        total = items.count()
        for i in range(min(total, MAX_TEMPS)):
            try:
                text = (items.nth(i).text_content(timeout=READ_TIMEOUT_MS)
                        or "").strip()
            except Exception:  # noqa: BLE001 — one bad row skips
                continue
            if text:
                temps.append(text[:40])
        count = total
    except Exception:  # noqa: BLE001 — temperature scan best-effort
        count = 0
    return {"url": url if isinstance(url, str) else "",
            "heading": heading, "count": int(count), "temps": temps}


STAGE_READERS = {
    "forecast": read_weather_state,
}


def capture_end_snapshot(page: Any) -> Dict[str, Any]:
    """Final pre-teardown state read (executor observe hook)."""
    return read_weather_state(page)


# -- stages file --------------------------------------------------------

def stages_path_for(trace_dir: Path, run_id: str) -> Path:
    return Path(trace_dir) / f"{run_id}{STAGES_SUFFIX}"


def write_stages(trace_dir: Path, run_id: str,
                 stages: List[Dict[str, Any]]) -> str:
    path = stages_path_for(trace_dir, run_id)
    payload = {"run_id": run_id, "stages": stages}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)
    return str(path)


def read_stages_file(path):
    """Load a stages file's stage list (delegates to contracts)."""
    return contracts_module.read_stages_file(path)


def stages_path_for_trace(trace_path):
    """Stages-file path next to a trace/report artifact, if derivable."""
    return contracts_module.stages_path_for_trace(trace_path)


def stages_for_trace(trace_path: str | None) -> List[Dict[str, Any]]:
    """Locate the stages file next to a trace/report artifact."""
    return read_stages_file(stages_path_for_trace(trace_path))


def stage_states(stages):
    """Latest captured state per stage name (delegates to contracts)."""
    return contracts_module.stage_states(stages)


def verify_bbc_weather(snapshot: Dict[str, Any] | None,
                       stages: List[Dict[str, Any]],
                       expected: Dict[str, Any]) -> Dict[str, Any]:
    """Judge a BBC Weather capture from recorded stage states.

    ``expected`` carries ``city``. BW1 judges the requested city
    page was served; BW2 judges temperatures were recorded.
    """
    states = stage_states(stages)
    if not states and not isinstance(snapshot, dict):
        return {"status": "unavailable", "checks": []}
    checks: List[Dict[str, Any]] = []
    city = contracts_module.expect_str(
        expected, "city", contract="weather").strip().lower()
    if city not in CITIES:
        raise contracts_module.ContractError(
            f"contract 'weather': expected['city'] unknown: "
            f"{city!r}")
    entry = CITIES[city]

    found = states.get("forecast")
    if found is None:
        return {"status": "verified", "checks": [
            {"check_id": "BW1", "satisfied": None,
             "detail": "forecast stage not captured"},
            {"check_id": "BW2", "satisfied": None,
             "detail": "forecast stage not captured"},
        ]}
    heading = str(found.get("heading") or "")
    url = str(found.get("url") or "")
    try:
        parsed_url = urlsplit(url)
        valid_origin = (parsed_url.scheme == "https"
                        and parsed_url.hostname == "www.bbc.com"
                        and parsed_url.port in (None, 443))
    except ValueError:
        parsed_url = None
        valid_origin = False
    weather_path = f"/weather/{entry[0]}" if entry else ""
    valid_path = bool(
        parsed_url and (parsed_url.path == weather_path
                        or parsed_url.path.startswith(weather_path + "/")))
    served = bool(
        entry and heading.startswith(entry[1])
        and valid_origin and valid_path)
    checks.append({
        "check_id": "BW1",
        "satisfied": bool(served),
        "detail": (f"city verified: {heading[:80]}" if served else
                   f"city mismatch: heading={heading[:60]!r}, "
                   f"url={url[:80]!r}, wanted {city!r}"),
    })

    temps = found.get("temps")
    if not isinstance(temps, list):
        temps = []
    texts = [t for t in temps if isinstance(t, str) and t.strip()]
    held = bool(served and texts)
    checks.append({
        "check_id": "BW2",
        "satisfied": bool(held),
        "detail": (f"{len(texts)} temperatures recorded, "
                   f"first: {texts[0][:40]}" if held else
                   "no temperatures recorded"),
    })
    return {"status": "verified", "checks": checks}
