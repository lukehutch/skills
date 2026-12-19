#!/usr/bin/env python3
"""Injector & CLI controller for the Single-Tab Gemini Fleet Control Panel (`gemini_fleet_panel.js`).

Replaces Gemini Web's broken Angular/WebChannel UI inside a single `gemini.google.com` tab with a
Trusted-Types-compliant dark telemetry dashboard that:
  1. Auto-discovers all logged-in `/u/<i>/` accounts via official same-origin GraphQL
     `UsagePageRefetchQuery` (`GET`) and tracks plan tier, 5-hour/weekly/daily quota bars, and
     live reset countdowns periodically.
  2. Monitors all active worker sessions across all accounts in one grid via round-robin
     `MaZiqc` + `hNvQHb` (`POST batchexecute`), showing authoritative backend status
     (`WORKING`, `DONE+DL`, `APPROVAL`, `RESUME`, `ZOMBIE`, `IDLE`), live thinking steps, and
     one-click direct `.zip` download & `NkpXw` abort.
  3. Launches brand-new `4 Neon High` (`THINKING_LEVEL_EXTENDED`) Task sessions (capturing the
     newly assigned `convId` from the `ROUTED` stream frame) and safely approves genuine Computer
     Use `remyConfirmationCard` prompts (always refusing Google Apps / Drive connect dialogs) via
     100% direct same-origin GraphQL `executeSubscription` + `x-goog-ext-525001261-bin` Protobuf
     routing headers (zero popups, zero tab switches, zero DOM clicking, zero minified symbols).
  4. Halts immediately on any CAPTCHA / `/sorry` / HTTP 429, pops up the genuine challenge page
     for the human user, and returns seamlessly to the Fleet Panel once cleared.
"""

import argparse
import base64
import fcntl
import json
import os
import pathlib
import subprocess
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PANEL_JS = SCRIPT_DIR / "gemini_fleet_panel.js"
STATE_DIR = pathlib.Path(
    os.environ.get("GEMINI_FLEET_STATE_DIR")
    or (pathlib.Path.home() / ".cache" / "gemini-web-fleet")
).expanduser()
ROSTER_FILE = STATE_DIR / "gemini_bus_roster.json"
SESSIONS_FILE = STATE_DIR / "gemini_backend_sessions.json"
STATE_FILE = STATE_DIR / "gemini_backend_state.json"
RESOURCES_FILE = STATE_DIR / "fleet_resources_state.json"
POOL_LOCK_FILE = STATE_DIR / "gemini_pool.lock"


def collect_seed_resources(force_refresh: bool = False, max_age_sec: int = 300) -> dict | None:
    """Load latest multi-resource survey snapshot (pi API/OAuth, agy CLI, Colab), refreshing if stale."""
    import time

    need_refresh = force_refresh or not RESOURCES_FILE.exists()
    if not need_refresh:
        try:
            age = time.time() - RESOURCES_FILE.stat().st_mtime
            if age > max_age_sec:
                need_refresh = True
        except Exception:
            need_refresh = True
    if need_refresh:
        fr_py = SCRIPT_DIR / "fleet_resources.py"
        if fr_py.is_file():
            try:
                subprocess.run(
                    [sys.executable, str(fr_py), "survey", "--skip-web", "--json"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=35,
                    check=False,
                )
            except Exception:
                pass
    if RESOURCES_FILE.exists():
        try:
            data = json.loads(RESOURCES_FILE.read_text())
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return None


def ab_eval(session: str, js: str, timeout: int = 30) -> object:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(POOL_LOCK_FILE, "a+") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            raw = subprocess.check_output(
                ["agent-browser", "--session", session, "eval", "--stdin"],
                input=js,
                text=True,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            ).strip()
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    if not raw:
        return None
    val = json.loads(raw)
    if isinstance(val, str) and (val.startswith("{") or val.startswith("[")):
        try:
            return json.loads(val)
        except Exception:
            return val
    return val


def collect_seed_sessions() -> list[dict]:
    """Load existing tracked sessions + latest live backend telemetry so the panel renders rich state immediately."""
    import re

    acked_map: dict[str, str] = {}
    conv_state: dict[str, dict] = {}
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text())
            for k, v in (st.get("acked") or {}).items():
                if isinstance(v, dict) and v.get("respId"):
                    acked_map[k] = str(v["respId"])
            for k, v in (st.get("convs") or {}).items():
                if isinstance(v, dict):
                    conv_state[k] = v
        except Exception:
            pass

    def map_kind(k: str) -> str:
        return {
            "LIVE": "WORKING",
            "DONE_ACKED": "IDLE",
            "DONE_WAIT": "IDLE",
            "DONE_APPROVAL": "APPROVAL",
            "DONE_RESUME": "RESUME",
        }.get(k, k or "UNKNOWN")

    def build_entry(acct: int, cid: str | None, name: str, project: str | None = None) -> dict:
        if not cid:
            return {
                "acct": acct,
                "convId": None,
                "name": name,
                "project": None,
                "kind": "FREE",
                "candState": None,
                "respId": None,
                "stepCount": 0,
                "lastStep": "",
                "lastChangeTs": None,
                "firstSeenTs": None,
                "lastPollTs": None,
                "ackedRespId": None,
            }
        key = f"{acct}:{cid}"
        cs = conv_state.get(key, {})
        proj = project or cs.get("project") or None
        return {
            "acct": acct,
            "convId": cid,
            "name": name,
            "project": proj,
            "kind": map_kind(str(cs.get("kind") or "")),
            "candState": cs.get("candState"),
            "respId": cs.get("respId"),
            "stepCount": cs.get("stepCount", 0),
            "lastStep": cs.get("lastStep", ""),
            "lastChangeTs": cs.get("lastChangeTs"),
            "firstSeenTs": cs.get("firstSeenTs"),
            "lastPollTs": cs.get("lastPollTs"),
            "ackedRespId": acked_map.get(key),
        }

    by_slot: dict[tuple[int, str], dict] = {}
    seen_cids: set[tuple[int, str]] = set()
    if SESSIONS_FILE.exists():
        try:
            extra = json.loads(SESSIONS_FILE.read_text())
            for entry in extra.get("sessions", []):
                acct = int(entry["acct"])
                raw_cid = entry.get("convId")
                cid = str(raw_cid).replace("c_", "", 1) if raw_cid else None
                name = str(entry.get("name") or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_slot"))
                proj = str(entry["project"]) if cid and entry.get("project") else None
                by_slot[(acct, name)] = build_entry(acct, cid, name, project=proj)
                if cid:
                    seen_cids.add((acct, cid))
        except Exception:
            pass
    if ROSTER_FILE.exists():
        try:
            roster = json.loads(ROSTER_FILE.read_text())
            for entry in roster.get("tabs", []):
                m = re.match(r"^https://gemini\.google\.com/u/(\d+)/app/([0-9a-f]+)", str(entry.get("url") or ""))
                if m:
                    acct, cid = int(m.group(1)), m.group(2)
                    name = str(entry.get("name") or f"u{acct}_{cid[:6]}")
                    if (acct, cid) not in seen_cids and (acct, name) not in by_slot:
                        by_slot[(acct, name)] = build_entry(acct, cid, name, project=entry.get("project"))
                        seen_cids.add((acct, cid))
        except Exception:
            pass
    return sorted(by_slot.values(), key=lambda x: (x["acct"], x["name"]))


def ab_tab_list(session: str) -> list[dict]:
    raw = subprocess.check_output(
        ["agent-browser", "--session", session, "tab", "list", "--json"],
        text=True,
        stderr=subprocess.STDOUT,
        timeout=20,
    ).strip()
    data = json.loads(raw)
    if isinstance(data, dict) and isinstance(data.get("tabs"), list):
        return data["tabs"]
    if isinstance(data, dict) and isinstance(data.get("data"), dict) and isinstance(data["data"].get("tabs"), list):
        return data["data"]["tabs"]
    return data if isinstance(data, list) else []


def ab_tab_select(session: str, idx_or_id: str) -> None:
    subprocess.check_call(
        ["agent-browser", "--session", session, "tab", str(idx_or_id)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        timeout=20,
    )


def cmd_inject(args: argparse.Namespace) -> int:
    import time

    if not PANEL_JS.exists():
        print(f"Missing panel bundle: {PANEL_JS}", file=sys.stderr)
        return 1
    src = PANEL_JS.read_text(encoding="utf-8")

    prev_tab_idx: str | None = None
    if args.target_url:
        tabs = ab_tab_list(args.session)
        for i, t in enumerate(tabs):
            if t.get("active"):
                prev_tab_idx = str(t.get("tabId") or t.get("targetId") or i)
                break
        want = args.target_url
        matched_sel: str | None = None
        for i, t in enumerate(tabs):
            u = str(t.get("url") or "")
            if want.startswith("exact:"):
                if u.rstrip("/") == want[len("exact:"):].rstrip("/"):
                    matched_sel = str(t.get("tabId") or t.get("targetId") or i)
                    break
            elif want in u:
                matched_sel = str(t.get("tabId") or t.get("targetId") or i)
                break
        if not matched_sel:
            print(f"No tab matching {want!r} found among {len(tabs)} tabs.", file=sys.stderr)
            return 2
        ab_tab_select(args.session, matched_sel)
        try:
            subprocess.call(
                ["agent-browser", "--session", args.session, "tab", "keep", "live"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        except Exception:
            pass
        time.sleep(0.5)

    try:
        # Verify page origin cleanly
        chk = ab_eval(
            args.session,
            "JSON.stringify({ origin: location.origin, href: location.href, ready: document.readyState })",
        )
        if not isinstance(chk, dict) or chk.get("origin") != "https://gemini.google.com":
            print(f"Refusing to inject: attached tab is not on https://gemini.google.com ({chk})", file=sys.stderr)
            return 2

        if args.seed:
            seed = collect_seed_sessions()
            ab_eval(args.session, f"(() => {{ window.__ZED_FLEET_SEED__ = {json.dumps(seed)}; return {len(seed)}; }})()")
            resources = collect_seed_resources(force_refresh=args.refresh_resources)
            if resources:
                ab_eval(args.session, f"(() => {{ window.__ZED_FLEET_RESOURCES__ = {json.dumps(resources)}; return 1; }})()")

        ab_eval(args.session, src, timeout=30)
        if args.wait_secs > 0:
            time.sleep(args.wait_secs)
        st = ab_eval(args.session, "JSON.stringify(window.__ZED_FLEET_PANEL__?.getState?.() || null)")
        print(json.dumps({"ok": True, "injectedOn": chk.get("href"), "panelState": st}, indent=2))
        return 0
    finally:
        if args.restore_tab and prev_tab_idx is not None:
            try:
                ab_tab_select(args.session, prev_tab_idx)
            except Exception:
                pass


def cmd_status(args: argparse.Namespace) -> int:
    st = ab_eval(args.session, "JSON.stringify(window.__ZED_FLEET_PANEL__?.getState?.() || { installed: false })")
    print(json.dumps(st, indent=2))
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    seed = collect_seed_sessions()
    res = ab_eval(
        args.session,
        f"JSON.stringify(window.__ZED_FLEET_PANEL__?.seedSessions?.({json.dumps(seed)}) || {{ ok: false }})",
    )
    print(json.dumps(res, indent=2))
    return 0


def cmd_sync_resources(args: argparse.Namespace) -> int:
    resources = collect_seed_resources(force_refresh=args.refresh)
    if not resources:
        print(json.dumps({"ok": False, "error": "no resources snapshot available"}))
        return 1
    payload = json.dumps(resources)
    js = (
        "(() => { "
        f"const res = {payload}; "
        "try { const ch = new BroadcastChannel('zed_fleet_sync_v1'); ch.postMessage({ type: 'RESOURCES_UPDATE', resources: res }); ch.close(); } catch (_) {} "
        "return JSON.stringify(window.__ZED_FLEET_PANEL__?.updateResources?.(res) || { ok: true, broadcastOnly: true }); "
        "})()"
    )
    res = ab_eval(args.session, js)
    print(json.dumps(res, indent=2))
    return 0


def cmd_eject(args: argparse.Namespace) -> int:
    ab_eval(args.session, "(() => { window.__ZED_FLEET_PANEL__?.destroy?.(); location.reload(); return 'reloading'; })()")
    print(json.dumps({"ok": True, "action": "reloading_native_gemini_ui"}))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Single-Tab Gemini Fleet Control Panel injector & CLI")
    p.add_argument("--session", default=os.environ.get("GEMINI_BROWSER_SESSION", "gemini-pool"), help="agent-browser session attached to the target gemini.google.com tab")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inject", help="Unwire Gemini UI and mount the Fleet Control Panel in the attached tab")
    pi.add_argument("--seed", action="store_true", help="Pre-seed tracked sessions, acked respIds & multi-resource telemetry")
    pi.add_argument("--refresh-resources", action="store_true", help="Force-refresh pi/agy/Colab survey before injecting")
    pi.add_argument("--target-url", default="", help="Optional URL substring (or exact:<url>) to select within --session")
    pi.add_argument("--restore-tab", action="store_true", help="Restore previously active tab after injection")
    pi.add_argument("--wait-secs", type=float, default=5.0, help="Seconds to wait after injection before reading state")
    pi.set_defaults(func=cmd_inject)

    ps = sub.add_parser("status", help="Read live state from the mounted Fleet Control Panel")
    ps.set_defaults(func=cmd_status)

    pd = sub.add_parser("seed", help="Push local tracked session roster into an already-mounted panel")
    pd.set_defaults(func=cmd_seed)

    pr = sub.add_parser("sync-resources", help="Push fresh pi/agy/Colab resource telemetry into the mounted panel")
    pr.add_argument("--refresh", action="store_true", help="Run a fresh fleet_resources.py survey first")
    pr.set_defaults(func=cmd_sync_resources)

    pe = sub.add_parser("eject", help="Destroy the panel and reload native Gemini Web UI")
    pe.set_defaults(func=cmd_eject)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
