"""The test lab's own small store: the editable settings file (prices, call length) and what the testers saved (credit, test calls).

lab_config.json   in the project folder: edit the prices and the longest call there.
data/lab.json     on the server only: starting credit per provider and the saved test calls.
"""

import json
import threading
import time
from pathlib import Path

from .config import ROOT

CONFIG = ROOT / "lab_config.json"
STATE = ROOT / "data" / "lab.json"
_lock = threading.Lock()
MAX_RESULTS = 500


def config() -> dict:
    """Read fresh each time, so an edit to the file shows on the next page load."""
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"max_call_minutes": 5, "prices_checked": "", "providers": {}}


def max_call_seconds() -> int:
    minutes = config().get("max_call_minutes", 5)
    return int(max(1, min(float(minutes) if isinstance(minutes, (int, float)) else 5, 60)) * 60)


def price(provider: str) -> float:
    p = (config().get("providers") or {}).get(provider) or {}
    value = p.get("price_per_minute", 0)
    return float(value) if isinstance(value, (int, float)) and value >= 0 else 0.0


def _read() -> dict:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"credit": data.get("credit") or {}, "results": data.get("results") or [], "agents": data.get("agents") or {},
            "checks": data.get("checks") or {}, "ticks": data.get("ticks") or {}}


def _write(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def state() -> dict:
    with _lock:
        return _read()


def option(provider: str, name: str, default: str = "") -> str:
    """A model or voice name from lab_config.json."""
    value = ((config().get("providers") or {}).get(provider) or {}).get(name)
    return value.strip() if isinstance(value, str) and value.strip() else default


def agent(provider: str) -> dict:
    """What was made on a provider for the lab (agent ids), and the fingerprint of the settings it was made from."""
    with _lock:
        return dict(_read()["agents"].get(provider) or {})


def set_agent(provider: str, made: dict) -> None:
    with _lock:
        data = _read()
        data["agents"][provider] = made
        _write(data)


def set_check(provider: str, outcome: dict) -> None:
    """The last key check of a provider: its state, the words shown and when. Never the key."""
    with _lock:
        data = _read()
        data["checks"][provider] = {**outcome, "at": time.strftime("%Y-%m-%d %H:%M", time.gmtime())}
        _write(data)


TICKS = ("interrupt", "cost")      # ticked by hand; the other checklist lines are worked out from the key check and the saved test calls


def set_tick(provider: str, item: str, done: bool) -> None:
    with _lock:
        data = _read()
        mine = set(data["ticks"].get(provider) or [])
        mine.add(item) if done else mine.discard(item)
        data["ticks"][provider] = sorted(mine)
        _write(data)


def set_credit(provider: str, dollars: float) -> None:
    with _lock:
        data = _read()
        data["credit"][provider] = round(max(0.0, min(dollars, 100000.0)), 2)
        _write(data)


def add_result(row: dict) -> dict:
    with _lock:
        data = _read()
        row = {**row, "id": int(time.time() * 1000), "at": time.strftime("%Y-%m-%d %H:%M", time.gmtime())}
        data["results"] = (data["results"] + [row])[-MAX_RESULTS:]
        _write(data)
        return row


def rate(result_id: int, stars: int) -> bool:
    with _lock:
        data = _read()
        for row in data["results"]:
            if row.get("id") == result_id:
                row["rating"] = max(1, min(int(stars), 5))
                _write(data)
                return True
        return False


def remove(result_id: int) -> bool:
    with _lock:
        data = _read()
        kept = [r for r in data["results"] if r.get("id") != result_id]
        if len(kept) == len(data["results"]):
            return False
        data["results"] = kept
        _write(data)
        return True


def usage(provider: str, results: list[dict]) -> dict:
    """Minutes used and money spent on one provider, from the saved test calls."""
    mine = [r for r in results if r.get("provider") == provider]
    return {"calls": len(mine), "minutes": round(sum(r.get("seconds", 0) for r in mine) / 60, 2), "cost": round(sum(r.get("cost", 0) for r in mine), 4)}
