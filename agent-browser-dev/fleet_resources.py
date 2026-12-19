#!/usr/bin/env python3
"""
Unified Multi-Resource Fleet Survey, Auth Helper, Parallel Multi-Lane Dispatcher & Colab Farm.

Coordinates ALL five compute & coding-agent resources across every Google AI Ultra account:
  - Lane A (ALWAYS ON — max out all browser-backed slots continuously; almost impossible to exhaust):
      Gemini Web UI (`gemini_backend.py`, up to 15 concurrent Task workers per Ultra account)
  - Lane B (RUNS SIMULTANEOUSLY IN PARALLEL WITH LANE A — two-stage parallel CLI/API lane):
      * Stage B1 (active FIRST, in parallel with Web UI): run BOTH `pi` Gemini API Key (`--provider google`)
        AND `pi` Google AI Ultra 3P OAuth (`--provider google-ai-ultra`) sessions AT THE SAME TIME across
        all accounts until BOTH pools are exhausted (both are separate pools from Web UI and `agy`).
      * Stage B2 (active ONCE Stage B1 is exhausted, STILL in parallel with Web UI): switch Lane B to
        parallel commandline `agy` worker sessions, each logged into a distinct account
        (`~/.agy/profiles/<name>`, isolated HOME, `--no-server`).
  - Offload Compute (PARALLEL NON-PMU COMPUTE ONLY — builds, tests, fuzzing, llvm-cov, GPU):
      Multi-account Google Colab `--high-mem` (`hm`) farm (`~/.colab/profiles/<name>`, isolated
      `CLOUDSDK_CONFIG`, `GOOGLE_APPLICATION_CREDENTIALS`, and `--config sessions.json`; up to 5 `hm`
      VMs per Ultra account; NEVER for `ZED_BENCH_REQUIRE_PMU=1` hardware-PMU scaling runs!).

Security: NEVER prints or logs OAuth tokens, refresh tokens, cookies, or API keys.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
HOME = Path.home()
ENV_FILE = Path(os.environ.get("FLEET_ENV_FILE", str(HOME / ".env")))
AGY_PROFILES_DIR = Path(os.environ.get("AGY_PROFILES_DIR", str(HOME / ".agy" / "profiles")))
PI_PROFILES_DIR = Path(os.environ.get("PI_PROFILES_DIR", str(HOME / ".pi" / "profiles")))
PI_API_PROFILES_DIR = Path(os.environ.get("PI_API_PROFILES_DIR", str(HOME / ".pi" / "api-profiles")))
PI_API_KEYS_DIR = Path(os.environ.get("PI_API_KEYS_DIR", str(HOME / ".pi" / "api-keys")))
COLAB_PROFILES_DIR = Path(os.environ.get("COLAB_PROFILES_DIR", str(HOME / ".colab" / "profiles")))
FLEET_STATE_DIR = Path(os.environ.get("GEMINI_FLEET_STATE_DIR", str(HOME / ".cache" / "gemini-web-fleet")))
COOLDOWN_FILE = FLEET_STATE_DIR / "resource_cooldowns.json"
RESOURCES_STATE_FILE = FLEET_STATE_DIR / "fleet_resources_state.json"

ENV_API_KEY_RE = re.compile(r"^\s*(?:export\s+)?(GOOGLE_GEMINI_API_KEY_(\d+))\s*=\s*(.+?)\s*$")

COLAB_SCOPES = (
    "openid,"
    "https://www.googleapis.com/auth/cloud-platform,"
    "https://www.googleapis.com/auth/userinfo.email,"
    "https://www.googleapis.com/auth/colaboratory"
)
DEFAULT_PI_OAUTH_MODEL = os.environ.get("FLEET_PI_OAUTH_MODEL", "gemini-4-neon:xhigh")
DEFAULT_PI_API_MODEL = os.environ.get("FLEET_PI_API_MODEL", "gemini-4-neon:xhigh")
DEFAULT_AGY_MODEL = os.environ.get("FLEET_AGY_MODEL", "gemini-4-neon-xhigh")
MAX_WEB_WORKERS_PER_ULTRA = 15
DEFAULT_MAX_HM_PER_COLAB_ACCT = 5

QUOTA_ERR_RE = re.compile(
    r"429|402|resource_exhausted|quota|rate.?limit|allowance|limit\s+reached|too\s+many\s+requests|prepayment\s+credits\s+are\s+depleted|oauth\s+refresh\s+failed",
    re.I,
)
PMU_FORBIDDEN_RE = re.compile(r"ZED_BENCH_REQUIRE_PMU\s*=\s*(?:1|true)", re.I)


def profile_sort_key(name: str) -> tuple[str, int, str]:
    m = re.match(r"^([a-zA-Z_-]+?)(\d+)$", name)
    if m:
        return (m.group(1), int(m.group(2)), name)
    return (name, 10**9, name)


def list_profile_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    dirs = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    dirs.sort(key=lambda p: profile_sort_key(p.name))
    return dirs


def find_bin(name: str, fallbacks: list[Path] | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    for p in fallbacks or []:
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return name


def agy_bin() -> str:
    return find_bin("agy", [HOME / "bin" / "agy", HOME / ".local" / "bin" / "agy"])


def pi_bin() -> str:
    return find_bin("pi", [HOME / "bin" / "pi", HOME / ".pi" / "agent" / "bin" / "pi"])


def colab_bin() -> str:
    return find_bin("colab", [HOME / ".local" / "bin" / "colab"])


def agy_env(profile_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(profile_dir),
            "DISPLAY": "",
            "SSH_CLIENT": "127.0.0.1 12345 22",
            "SSH_TTY": "/dev/pts/0",
            "CARGO_HOME": env.get("CARGO_HOME", str(HOME / ".cargo")),
            "RUSTUP_HOME": env.get("RUSTUP_HOME", str(HOME / ".rustup")),
            "XDG_CACHE_HOME": env.get("XDG_CACHE_HOME", str(HOME / ".cache")),
            "GIT_CONFIG_GLOBAL": env.get("GIT_CONFIG_GLOBAL", str(HOME / ".gitconfig")),
            "PATH": f"{HOME / 'bin'}:{HOME / '.local' / 'bin'}:{HOME / '.cargo' / 'bin'}:{env.get('PATH', '')}",
        }
    )
    return env


def colab_env(profile_dir: Path) -> dict[str, str]:
    gcloud_dir = profile_dir / "gcloud"
    adc_path = profile_dir / "adc.json"
    if not adc_path.exists():
        cand = gcloud_dir / "application_default_credentials.json"
        if cand.is_file():
            adc_path = cand
    env = os.environ.copy()
    env["CLOUDSDK_CONFIG"] = str(gcloud_dir)
    env["GOOGLE_APPLICATION_CREDENTIALS"] = str(adc_path)
    return env


def colab_base_cmd(profile_dir: Path) -> list[str]:
    return [colab_bin(), "--auth=adc", "--config", str(profile_dir / "sessions.json")]


def load_cooldowns() -> dict[str, dict[str, Any]]:
    try:
        if COOLDOWN_FILE.is_file():
            data = json.loads(COOLDOWN_FILE.read_text())
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_cooldowns(data: dict[str, dict[str, Any]]) -> None:
    FLEET_STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = COOLDOWN_FILE.with_name(f"{COOLDOWN_FILE.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(COOLDOWN_FILE)


def is_cooled_down(service: str, profile: str) -> tuple[bool, float]:
    cd = load_cooldowns().get(f"{service}:{profile}")
    if not cd:
        return (False, 0.0)
    rem = float(cd.get("until", 0)) - time.time()
    return (rem > 0, max(0.0, rem))


def mark_cooldown(service: str, profile: str, seconds: float, reason: str) -> None:
    data = load_cooldowns()
    data[f"{service}:{profile}"] = {
        "until": time.time() + max(60.0, seconds),
        "reason": reason[:200],
        "markedAt": int(time.time()),
    }
    save_cooldowns(data)


def read_email_hint(profile_dir: Path) -> str | None:
    ef = profile_dir / "email.txt"
    if ef.is_file():
        val = ef.read_text().strip()
        if "@" in val:
            return val.lower()
    return None


def read_env_gemini_api_key_slots() -> list[dict[str, Any]]:
    """Discover packed `GOOGLE_GEMINI_API_KEY_<i>` entries in `~/.env` (NEVER returns key values!)."""
    slots: dict[int, str] = {}
    if ENV_FILE.is_file():
        try:
            for ln in ENV_FILE.read_text(errors="replace").splitlines():
                s = ln.strip()
                if not s or s.startswith("#"):
                    continue
                m = ENV_API_KEY_RE.match(s)
                if m:
                    var_name, idx_s, raw_val = m.group(1), m.group(2), m.group(3)
                    val = raw_val.strip().strip('"').strip("'")
                    if len(val) >= 10:
                        slots[int(idx_s)] = var_name
        except Exception:
            pass
    # Also detect any exported GOOGLE_GEMINI_API_KEY_<i> in process env
    for k, v in os.environ.items():
        m = re.match(r"^GOOGLE_GEMINI_API_KEY_(\d+)$", k)
        if m and len(v.strip()) >= 10:
            slots[int(m.group(1))] = k
    res = []
    for idx in sorted(slots):
        slot_id = f"api{idx}"
        cd, cd_rem = is_cooled_down("pi-api-key", slot_id)
        res.append(
            {
                "slot": slot_id,
                "index": idx,
                "envVar": slots[idx],
                "source": str(ENV_FILE) if ENV_FILE.is_file() else "env",
                "ready": True,
                "cooledDown": cd,
                "cooldownSec": int(cd_rem),
            }
        )
    return res


def _resolve_env_gemini_api_key_secret(slot: str) -> str | None:
    """Resolve the raw secret for `api<i>` / `<i>` / `GOOGLE_GEMINI_API_KEY_<i>` in-memory ONLY."""
    m = re.match(r"^(?:GOOGLE_GEMINI_API_KEY_|api|gemini)?(\d+)$", slot.strip())
    if not m:
        return None
    idx = int(m.group(1))
    var = f"GOOGLE_GEMINI_API_KEY_{idx}"
    if os.environ.get(var, "").strip():
        return os.environ[var].strip()
    if ENV_FILE.is_file():
        for ln in ENV_FILE.read_text(errors="replace").splitlines():
            mm = ENV_API_KEY_RE.match(ln.strip())
            if mm and int(mm.group(2)) == idx:
                val = mm.group(3).strip().strip('"').strip("'")
                if len(val) >= 10:
                    return val
    return None


def write_email_hint(profile_dir: Path, email: str | None) -> None:
    if email and "@" in email:
        try:
            (profile_dir / "email.txt").write_text(email.strip().lower() + "\n")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 1. Live Probes (Zero Secrets Printed)
# ---------------------------------------------------------------------------


def probe_web_accounts(live: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {"source": "none", "accounts": [], "error": None}
    backend = SCRIPT_DIR / "gemini_backend.py"
    if live and backend.is_file():
        try:
            r = subprocess.run(
                [sys.executable, str(backend), "quota"],
                capture_output=True,
                text=True,
                timeout=35,
            )
            if r.returncode == 0 and r.stdout.strip():
                parsed = json.loads(r.stdout)
                if isinstance(parsed, list):
                    accts = []
                    for item in parsed:
                        tier = str(item.get("subscriptionTier") or item.get("tier") or "")
                        is_dasher = bool(item.get("isDasherAccount") or item.get("isDasher"))
                        pools = item.get("pools") or []
                        has_gxu = any("GXU_" in str(p.get("poolType", "")) for p in pools if isinstance(p, dict))
                        is_ultra = (tier.upper() == "TIER2" or "ultra" in tier.lower() or has_gxu) and not is_dasher
                        plan = "AI Ultra" if is_ultra else ("Workspace" if is_dasher else (tier or "Unknown"))
                        p5 = next((p for p in pools if str(p.get("poolType", "")) == "GXU_FIVE_HOURLY"), None)
                        pw = next((p for p in pools if str(p.get("poolType", "")) == "GXU_WEEKLY"), None)
                        pct5 = None if not isinstance(p5, dict) or p5.get("percentageUsed") is None else round(float(p5["percentageUsed"]) * 100.0, 1)
                        pctw = None if not isinstance(pw, dict) or pw.get("percentageUsed") is None else round(float(pw["percentageUsed"]) * 100.0, 1)
                        accts.append(
                            {
                                "acct": item.get("acct"),
                                "email": (item.get("email") or "").strip().lower() or None,
                                "plan": plan,
                                "isUltra": is_ultra,
                                "pct5h": pct5,
                                "pctWeekly": pctw,
                                "maxWorkers": MAX_WEB_WORKERS_PER_ULTRA if is_ultra else 0,
                            }
                        )
                    out["source"] = "live_quota"
                    out["accounts"] = accts
                    return out
        except Exception as exc:
            out["error"] = f"live web quota unavailable ({type(exc).__name__}: {exc})"

    # Fallback to cached sessions file
    sess_file = FLEET_STATE_DIR / "gemini_backend_sessions.json"
    if sess_file.is_file():
        try:
            raw = json.loads(sess_file.read_text())
            sessions = raw.get("sessions", []) if isinstance(raw, dict) else []
            by_acct: dict[int, int] = {}
            for s in sessions:
                if isinstance(s, dict) and "acct" in s:
                    a = int(s["acct"])
                    by_acct[a] = by_acct.get(a, 0) + 1
            out["source"] = "cached_sessions"
            out["accounts"] = [
                {
                    "acct": a,
                    "email": None,
                    "plan": "AI Ultra (cached)",
                    "isUltra": True,
                    "trackedWorkers": cnt,
                    "maxWorkers": MAX_WEB_WORKERS_PER_ULTRA,
                }
                for a, cnt in sorted(by_acct.items())
            ]
        except Exception as exc:
            out["error"] = str(exc)
    return out


def _pi_auth_check(agent_dir: Path, provider: str) -> dict[str, Any]:
    try:
        r = subprocess.run(
            [pi_bin(), "--agent-dir", str(agent_dir), "auth", "check", "--provider", provider, "--json", "--no-refresh"],
            capture_output=True,
            text=True,
            timeout=12,
        )
        txt = (r.stdout or "").strip()
        if txt.startswith("{"):
            return json.loads(txt)
        return {"status": "error", "reason": (r.stderr or txt)[:160]}
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}


def probe_pi_profile(profile_dir: Path) -> dict[str, Any]:
    name = profile_dir.name
    ultra_chk = _pi_auth_check(profile_dir, "google-ai-ultra")
    api_chk = _pi_auth_check(profile_dir, "google")
    expires_ms: int | None = None
    auth_file = profile_dir / "auth.json"
    if auth_file.is_file():
        try:
            auth_data = json.loads(auth_file.read_text())
            u = auth_data.get("google-ai-ultra")
            if isinstance(u, dict) and isinstance(u.get("expires"), (int, float)):
                expires_ms = int(u["expires"])
        except Exception:
            pass
    key_file = PI_API_KEYS_DIR / f"{name}.key"
    has_key_file = key_file.is_file() and key_file.stat().st_size > 10
    api_ready = api_chk.get("status") == "ready" or has_key_file
    oauth_ready = ultra_chk.get("status") == "ready"
    oauth_cd, oauth_cd_rem = is_cooled_down("pi-oauth", name)
    api_cd, api_cd_rem = is_cooled_down("pi-api-key", name)
    return {
        "profile": name,
        "dir": str(profile_dir),
        "email": read_email_hint(profile_dir),
        "oauthReady": oauth_ready,
        "oauthStatus": ultra_chk.get("status"),
        "oauthReason": ultra_chk.get("reason"),
        "oauthAccessExpiresMs": expires_ms,
        "oauthCooledDown": oauth_cd,
        "oauthCooldownSec": int(oauth_cd_rem),
        "apiReady": api_ready,
        "apiSource": "auth.json" if api_chk.get("status") == "ready" else ("key_file" if has_key_file else "none"),
        "apiCooledDown": api_cd,
        "apiCooldownSec": int(api_cd_rem),
    }


def probe_agy_profile(profile_dir: Path, check_quota: bool = True) -> dict[str, Any]:
    name = profile_dir.name
    env = agy_env(profile_dir)
    email: str | None = read_email_hint(profile_dir)
    signed_in = False
    status_err: str | None = None
    try:
        r = subprocess.run([agy_bin(), "login", "--status"], env=env, capture_output=True, text=True, timeout=15)
        out = (r.stdout + "\n" + r.stderr).strip()
        m = re.search(r"Signed in as\s+([^\s()]+@[^\s()]+)", out, re.I)
        if m:
            email = m.group(1).strip().lower()
            write_email_hint(profile_dir, email)
            signed_in = True
        elif r.returncode == 0:
            signed_in = True
        else:
            status_err = out[:160]
    except Exception as exc:
        status_err = str(exc)

    weekly_rem: float | None = None
    weekly_reset: str | None = None
    five_h_rem: float | None = None
    if signed_in and check_quota:
        try:
            r = subprocess.run([agy_bin(), "usage", "--json"], env=env, capture_output=True, text=True, timeout=20)
            if r.returncode == 0 and r.stdout.strip().startswith("{"):
                payload = json.loads(r.stdout)
                groups = payload.get("command", {}).get("data", {}).get("groups", [])
                for g in groups:
                    if "gemini" in str(g.get("name", "")).lower():
                        for b in g.get("buckets", []):
                            bid = str(b.get("id", ""))
                            if bid == "gemini-weekly" or b.get("window") == "weekly":
                                weekly_rem = float(b.get("remaining_fraction", 0.0))
                                weekly_reset = b.get("reset_time")
                            elif bid == "gemini-5h" or b.get("window") == "5h":
                                if not b.get("disabled"):
                                    five_h_rem = float(b.get("remaining_fraction", 0.0))
        except Exception:
            pass

    cd, cd_rem = is_cooled_down("agy", name)
    has_quota = (weekly_rem is None or weekly_rem > 0.0) and (five_h_rem is None or five_h_rem > 0.0)
    return {
        "profile": name,
        "dir": str(profile_dir),
        "email": email,
        "signedIn": signed_in,
        "statusErr": status_err,
        "weeklyRemainingPct": None if weekly_rem is None else round(weekly_rem * 100.0, 1),
        "fiveHourRemainingPct": None if five_h_rem is None else round(five_h_rem * 100.0, 1),
        "weeklyReset": weekly_reset,
        "hasGeminiQuota": signed_in and has_quota and not cd,
        "cooledDown": cd,
        "cooldownSec": int(cd_rem),
    }


def _resolve_adc_email(profile_dir: Path) -> str | None:
    """Resolve Google account email for a Colab ADC profile without ever printing tokens."""
    env = colab_env(profile_dir)
    try:
        r = subprocess.run(
            ["gcloud", "auth", "application-default", "print-access-token"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        tok = (r.stdout or "").strip()
        if r.returncode != 0 or not tok:
            return None
        req = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {tok}"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        em = str(info.get("email") or "").strip().lower()
        if "@" in em:
            write_email_hint(profile_dir, em)
            return em
    except Exception:
        pass
    return None


def probe_colab_profile(profile_dir: Path, live: bool = True, resolve_email: bool = False) -> dict[str, Any]:
    name = profile_dir.name
    adc_a = profile_dir / "adc.json"
    adc_b = profile_dir / "gcloud" / "application_default_credentials.json"
    has_adc = adc_a.is_file() or adc_b.is_file()
    email = read_email_hint(profile_dir)
    if has_adc and not email and resolve_email:
        email = _resolve_adc_email(profile_dir)

    balance: float | None = None
    rate: float | None = None
    active_vms: int | None = None
    live_err: str | None = None
    if has_adc and live:
        try:
            r = subprocess.run(
                colab_base_cmd(profile_dir) + ["usage"],
                env=colab_env(profile_dir),
                capture_output=True,
                text=True,
                timeout=20,
            )
            txt = (r.stdout + "\n" + r.stderr).strip()
            if r.returncode == 0:
                m_bal = re.search(r"Current balance:\s*([0-9.]+)", txt)
                m_rate = re.search(r"Usage rate:\s*([0-9.]+)", txt)
                m_act = re.search(r"Active assignments:\s*(\d+)", txt)
                if m_bal:
                    balance = float(m_bal.group(1))
                if m_rate:
                    rate = float(m_rate.group(1))
                if m_act:
                    active_vms = int(m_act.group(1))
            else:
                live_err = txt[:160]
        except Exception as exc:
            live_err = str(exc)

    return {
        "profile": name,
        "dir": str(profile_dir),
        "email": email,
        "hasAdc": has_adc,
        "balanceUnits": balance,
        "usageRatePerHr": rate,
        "activeVms": active_vms,
        "maxHmVms": DEFAULT_MAX_HM_PER_COLAB_ACCT if has_adc else 0,
        "liveErr": live_err,
    }


def run_survey(
    *,
    live_web: bool = True,
    live_agy_quota: bool = True,
    live_colab: bool = True,
    resolve_colab_emails: bool = False,
) -> dict[str, Any]:
    web = probe_web_accounts(live=live_web)
    pi_dirs = list_profile_dirs(PI_PROFILES_DIR)
    agy_dirs = list_profile_dirs(AGY_PROFILES_DIR)
    colab_dirs = list_profile_dirs(COLAB_PROFILES_DIR)

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        pi_futs = [ex.submit(probe_pi_profile, d) for d in pi_dirs]
        agy_futs = [ex.submit(probe_agy_profile, d, live_agy_quota) for d in agy_dirs]
        colab_futs = [ex.submit(probe_colab_profile, d, live_colab, resolve_colab_emails) for d in colab_dirs]
        pi_res = [f.result() for f in pi_futs]
        agy_res = [f.result() for f in agy_futs]
        colab_res = [f.result() for f in colab_futs]

    # Discover packed GOOGLE_GEMINI_API_KEY_<i> entries in ~/.env (indices 0..n-1; independent of web u/<K>)
    env_api_slots = read_env_gemini_api_key_slots()
    env_gemini_key = bool(os.environ.get("GEMINI_API_KEY"))
    extra_key_files = (
        sorted(p.stem for p in PI_API_KEYS_DIR.glob("*.key") if p.stat().st_size > 10)
        if PI_API_KEYS_DIR.is_dir()
        else []
    )
    pi_auth_api_profs = [p["profile"] for p in pi_res if p["apiReady"]]
    total_api_keys_configured = len(env_api_slots) + len(
        [p for p in pi_auth_api_profs if f"api{re.sub(r'[^0-9]', '', p)}" not in {s["slot"] for s in env_api_slots}]
    )

    # Cross-resource reconciliation: determine target Ultra account count & known emails
    web_ultra = [a for a in web.get("accounts", []) if a.get("isUltra")]
    all_emails: list[str] = []
    for src in (
        [a.get("email") for a in web_ultra],
        [a.get("email") for a in agy_res if a.get("signedIn")],
        [a.get("email") for a in colab_res if a.get("hasAdc")],
        [a.get("email") for a in pi_res if a.get("oauthReady")],
    ):
        for em in src:
            if em and em not in all_emails:
                all_emails.append(em)

    all_profile_names = sorted(
        {p["profile"] for p in pi_res} | {a["profile"] for a in agy_res} | {c["profile"] for c in colab_res},
        key=profile_sort_key,
    )
    target_ultra_count = max(
        len(web_ultra),
        len(all_emails),
        len(all_profile_names),
        total_api_keys_configured,
        sum(1 for p in pi_res if p["oauthReady"]),
        sum(1 for a in agy_res if a["signedIn"]),
        sum(1 for c in colab_res if c["hasAdc"]),
    )
    expected_profiles = list(all_profile_names)
    idx = 0
    while len(expected_profiles) < target_ultra_count:
        cand = f"gemini{idx}"
        if cand not in expected_profiles:
            expected_profiles.append(cand)
        idx += 1
    expected_profiles.sort(key=profile_sort_key)

    pi_by = {p["profile"]: p for p in pi_res}
    agy_by = {a["profile"]: a for a in agy_res}
    colab_by = {c["profile"]: c for c in colab_res}

    setup_prompts: list[dict[str, str]] = []
    script_ref = f"python3 {SCRIPT_DIR / 'fleet_resources.py'}"

    # Check if web UI has fewer Ultra logins than CLI/API/Colab profiles
    web_emails = {a["email"] for a in web_ultra if a.get("email")}
    if len(web_ultra) < target_ultra_count:
        missing_web = [e for e in all_emails if e not in web_emails]
        setup_prompts.append(
            {
                "service": "web",
                "reason": (
                    f"Chrome Gemini Web UI has {len(web_ultra)} Ultra account(s), but {target_ultra_count} "
                    f"accounts are known across CLI/API/Colab profiles"
                    + (f" (missing in Chrome: {', '.join(missing_web)})" if missing_web else "")
                ),
                "command": (
                    "Open https://gemini.google.com in your attached Chrome window -> click profile avatar -> "
                    "Add another account for each missing Ultra login, then re-run: "
                    f"python3 {SCRIPT_DIR / 'gemini_backend.py'} quota"
                ),
            }
        )

    # Packed Gemini API keys in ~/.env (GOOGLE_GEMINI_API_KEY_0..N-1; $100/mo AI Studio promo credit each)
    if total_api_keys_configured < target_ultra_count:
        missing_n = target_ultra_count - total_api_keys_configured
        next_idx = len(env_api_slots)
        setup_prompts.append(
            {
                "service": "pi-api-key",
                "reason": (
                    f"{total_api_keys_configured}/{target_ultra_count} packed Gemini API keys configured in "
                    f"{ENV_FILE} ({missing_n} more Ultra account(s) can unlock another $100/mo free AI Studio "
                    "promo credit: sign up on aistudio.google.com, add billing + non-recurring $5, link billing "
                    "to a new API key, accept the $100/mo promo offer)"
                ),
                "command": (
                    f"Append GOOGLE_GEMINI_API_KEY_{next_idx}=<key> (through _{target_ultra_count - 1}) "
                    f"to {ENV_FILE} (chmod 600 {ENV_FILE})"
                ),
            }
        )

    for prof in expected_profiles:
        em = (agy_by.get(prof) or {}).get("email") or (colab_by.get(prof) or {}).get("email") or ""
        em_tag = f" ({em})" if em else ""
        if prof not in pi_by or not pi_by[prof]["oauthReady"]:
            why = (pi_by.get(prof) or {}).get("oauthReason") or "not configured / 7-day OAuth expired"
            setup_prompts.append(
                {
                    "service": "pi-oauth",
                    "profile": prof,
                    "reason": f"pi Google AI Ultra OAuth ($100/mo x 12mo 3P credit) missing/expired for {prof}{em_tag}: {why}",
                    "command": f"{script_ref} login pi-oauth {prof}",
                }
            )
        if prof not in agy_by or not agy_by[prof]["signedIn"]:
            setup_prompts.append(
                {
                    "service": "agy",
                    "profile": prof,
                    "reason": f"agy CLI OAuth not signed in for {prof}{em_tag}",
                    "command": f"{script_ref} login agy {prof}",
                }
            )
        if prof not in colab_by or not colab_by[prof]["hasAdc"]:
            setup_prompts.append(
                {
                    "service": "colab",
                    "profile": prof,
                    "reason": (
                        f"Colab ADC login missing for {prof}{em_tag} "
                        f"(worth ~{DEFAULT_MAX_HM_PER_COLAB_ACCT}x 8-core/50GB high-mem VMs; "
                        f"ignore gcloud's harmless 'Cannot find a quota project to add to ADC' warning — do NOT run set-quota-project)"
                    ),
                    "command": f"{script_ref} login colab {prof}",
                }
            )

    ready_pi_api = [s["slot"] for s in env_api_slots if s["ready"] and not s["cooledDown"]]
    for p in pi_res:
        if p["apiReady"] and not p["apiCooledDown"] and p["profile"] not in ready_pi_api:
            ready_pi_api.append(p["profile"])
    ready_pi_oauth = [p["profile"] for p in pi_res if p["oauthReady"] and not p["oauthCooledDown"]]
    ready_agy = [a["profile"] for a in agy_res if a["hasGeminiQuota"]]
    ready_colab = [c["profile"] for c in colab_res if c["hasAdc"] and not c.get("liveErr")]
    total_cu = sum(c["balanceUnits"] or 0.0 for c in colab_res if c["hasAdc"])

    report = {
        "ts": int(time.time()),
        "targetUltraCount": target_ultra_count,
        "expectedProfiles": expected_profiles,
        "web": web,
        "pi": pi_res,
        "piApiEnvSlots": env_api_slots,
        "envGeminiApiKey": env_gemini_key,
        "extraApiKeyFiles": extra_key_files,
        "agy": agy_res,
        "colab": colab_res,
        "prioritySummary": {
            "tier1_webUiMaxSlots": len(web_ultra) * MAX_WEB_WORKERS_PER_ULTRA,
            "tier1_webUltraAccounts": len(web_ultra),
            "tier2a_piApiKeyReady": ready_pi_api,
            "tier2b_piOAuthReady": ready_pi_oauth,
            "tier3_agyQuotaReady": ready_agy,
            "tier3_agyAllowedNow": len(ready_pi_api) == 0 and len(ready_pi_oauth) == 0 and not env_gemini_key,
            "colabReadyAccounts": ready_colab,
            "colabMaxHighMemVms": len(ready_colab) * DEFAULT_MAX_HM_PER_COLAB_ACCT,
            "colabTotalComputeUnits": round(total_cu, 2),
        },
        "setupGaps": setup_prompts,
    }
    try:
        FLEET_STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = RESOURCES_STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, indent=2))
        tmp.chmod(0o600)
        tmp.replace(RESOURCES_STATE_FILE)
    except Exception:
        pass
    return report


def print_survey_human(rep: dict[str, Any]) -> None:
    ps = rep["prioritySummary"]
    print("=== MULTI-RESOURCE FLEET STARTUP SURVEY ===")
    print(f"Discovered Ultra account target: {rep['targetUltraCount']} ({', '.join(rep['expectedProfiles'])})")
    print()

    web = rep["web"]
    print(f"[Lane A — ALWAYS ON] Gemini Web UI (source={web['source']}):")
    if web.get("error"):
        print(f"  note: {web['error']}")
    for a in web.get("accounts", []):
        em = a.get("email") or "(email cached)"
        q = ""
        if a.get("pct5h") is not None or a.get("pctWeekly") is not None:
            q = f" 5h={a.get('pct5h')}% wk={a.get('pctWeekly')}%"
        elif a.get("trackedWorkers") is not None:
            q = f" tracked={a.get('trackedWorkers')}"
        print(f"  u/{a['acct']}: {a['plan']} | {em} | max_workers={a['maxWorkers']}{q}")
    print(f"  => Max concurrent Web UI slots: {ps['tier1_webUiMaxSlots']} across {ps['tier1_webUltraAccounts']} Ultra account(s)")
    print()

    print("[Lane B1 — IN PARALLEL WITH WEB UI] pi CLI (Gemini API Key + 3P Ultra OAuth AT THE SAME TIME):")
    api_slots = rep.get("piApiEnvSlots", [])
    print(f"  Packed ~/.env API keys ($100/mo AI Studio promo each; indices independent of web u/<K>): {len(api_slots)}/{rep['targetUltraCount']}")
    for s in api_slots:
        st = f"COOLDOWN({s['cooldownSec']}s)" if s["cooledDown"] else "READY"
        print(f"    {s['slot']:8s} ({s['envVar']}): {st}")
    print(f"  pi 3P Ultra OAuth profiles ($100/mo x 12mo separate from Web UI & agy):")
    for p in rep["pi"]:
        oauth_s = "READY" if p["oauthReady"] else f"MISSING({p['oauthReason']})"
        if p["oauthCooledDown"]:
            oauth_s = f"COOLDOWN({p['oauthCooldownSec']}s)"
        print(f"    {p['profile']:8s}: pi-oauth={oauth_s}")
    print()

    print("[Lane B2 — IN PARALLEL WITH WEB UI AFTER B1 EXHAUSTED] agy CLI (1 Worker Per Account):")
    for a in rep["agy"]:
        if not a["signedIn"]:
            print(f"  {a['profile']:8s}: NOT_SIGNED_IN ({a.get('statusErr')})")
        else:
            wk = "?" if a["weeklyRemainingPct"] is None else f"{a['weeklyRemainingPct']}%"
            fh = "disabled/?" if a["fiveHourRemainingPct"] is None else f"{a['fiveHourRemainingPct']}%"
            rst = f" reset={a['weeklyReset']}" if a.get("weeklyReset") else ""
            print(f"  {a['profile']:8s}: {a['email'] or '?':30s} | Gemini wk={wk:>6s} 5h={fh:>10s}{rst}")
    print(f"  => agy fallback currently permitted: {ps['tier3_agyAllowedNow']} (ready w/ quota: {ps['tier3_agyQuotaReady']})")
    print()

    print("[Offload Compute — NON-PMU ONLY] Multi-Account Colab High-Mem (`--high-mem`) Farm:")
    for c in rep["colab"]:
        if not c["hasAdc"]:
            print(f"  {c['profile']:8s}: NO_ADC")
        elif c.get("liveErr"):
            print(f"  {c['profile']:8s}: ADC_OK (live check err: {c['liveErr']})")
        else:
            bal = "?" if c["balanceUnits"] is None else f"{c['balanceUnits']:.1f} CU"
            act = "?" if c["activeVms"] is None else f"{c['activeVms']}/{c['maxHmVms']} VMs"
            em = f" ({c['email']})" if c.get("email") else ""
            print(f"  {c['profile']:8s}: {bal:>11s} | active={act} | rate={c['usageRatePerHr']}/hr{em}")
    print(
        f"  => Ready Colab accounts: {len(ps['colabReadyAccounts'])} "
        f"(up to {ps['colabMaxHighMemVms']} high-mem VMs, {ps['colabTotalComputeUnits']} total CU)"
    )
    print()

    gaps = rep["setupGaps"]
    if not gaps:
        print("ALL ACCOUNTS FULLY CONFIGURED ACROSS ALL 5 RESOURCES.")
    else:
        print(f"=== SETUP GAPS DETECTED ({len(gaps)} action(s) available) ===")
        by_svc: dict[str, list[dict[str, str]]] = {}
        for g in gaps:
            by_svc.setdefault(g["service"], []).append(g)
        for svc, items in by_svc.items():
            print(f"\n[{svc}] ({len(items)} missing/expired):")
            for it in items:
                print(f"  - {it['reason']}")
                print(f"    Run: {it['command']}")


# ---------------------------------------------------------------------------
# 2. Per-Account Interactive Login Helpers
# ---------------------------------------------------------------------------


def cmd_login(args: argparse.Namespace) -> int:
    svc = args.service
    prof = args.profile
    if svc == "agy":
        pdir = AGY_PROFILES_DIR / prof
        gdir = pdir / ".gemini"
        if not args.print_only:
            gdir.mkdir(parents=True, exist_ok=True)
            pdir.chmod(0o700)
            skills_src = HOME / ".gemini" / "skills"
            skills_dst = gdir / "skills"
            if skills_src.is_dir() and not skills_dst.exists():
                skills_dst.symlink_to(skills_src)
        cmd = [agy_bin(), "login"] + (["--no-browser"] if args.no_browser else [])
        print(f"# Isolated agy OAuth login for profile '{prof}' ({pdir}):")
        print(f"HOME={shlex.quote(str(pdir))} {shlex.join(cmd)}")
        if args.print_only:
            return 0
        rc = subprocess.call(cmd, env=agy_env(pdir))
        if rc == 0:
            info = probe_agy_profile(pdir, check_quota=False)
            print(f"Verified agy profile '{prof}': signedIn={info['signedIn']} email={info['email']}")
        return rc

    if svc in ("pi-oauth", "pi-api-key"):
        pdir = PI_PROFILES_DIR / prof
        if not args.print_only:
            pdir.mkdir(parents=True, exist_ok=True)
            pdir.chmod(0o700)
        if svc == "pi-oauth":
            cmd = [pi_bin(), "--agent-dir", str(pdir), "auth", "login", "google-ai-ultra"]
            if args.no_browser:
                cmd.append("--no-browser")
        else:
            cmd = [pi_bin(), "--agent-dir", str(pdir), "auth", "login", "google", "--api-key"]
        print(f"# Isolated {svc} login for profile '{prof}' ({pdir}):")
        print(shlex.join(cmd))
        if args.print_only:
            return 0
        rc = subprocess.call(cmd)
        if rc == 0:
            if args.email:
                write_email_hint(pdir, args.email)
            prov = "google-ai-ultra" if svc == "pi-oauth" else "google"
            chk = _pi_auth_check(pdir, prov)
            print(f"Verified {svc} profile '{prof}': {chk}")
        return rc

    if svc == "colab":
        pdir = COLAB_PROFILES_DIR / prof
        gdir = pdir / "gcloud"
        adc_link = pdir / "adc.json"
        if not args.print_only:
            gdir.mkdir(parents=True, exist_ok=True)
            pdir.chmod(0o700)
            gdir.chmod(0o700)
        cmd = ["gcloud", "auth", "application-default", "login", f"--scopes={COLAB_SCOPES}"]
        if args.no_browser:
            cmd.append("--no-launch-browser")
        print(f"# Isolated Colab ADC OAuth login for Ultra profile '{prof}' ({pdir}):")
        print(
            "# NOTE: Ignore gcloud's harmless 'WARNING: Cannot find a quota project to add to ADC' — "
            "do NOT run `gcloud auth application-default set-quota-project` (Colab does not use a GCP quota project)."
        )
        print(
            f"mkdir -p {shlex.quote(str(gdir))} && "
            f"CLOUDSDK_CONFIG={shlex.quote(str(gdir))} {shlex.join(cmd)} && "
            f"ln -sf gcloud/application_default_credentials.json {shlex.quote(str(adc_link))}"
        )
        if args.print_only:
            return 0
        env = os.environ.copy()
        env["CLOUDSDK_CONFIG"] = str(gdir)
        rc = subprocess.call(cmd, env=env)
        if rc == 0:
            if adc_link.is_symlink() or adc_link.exists():
                adc_link.unlink()
            adc_link.symlink_to("gcloud/application_default_credentials.json")
            em = args.email or _resolve_adc_email(pdir)
            write_email_hint(pdir, em)
            info = probe_colab_profile(pdir, live=True)
            print(
                f"Verified Colab profile '{prof}': email={info['email']} balance={info['balanceUnits']} CU "
                "(any gcloud quota-project warning above is harmless and can be ignored)"
            )
        return rc

    print(f"Unknown service: {svc}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# 3. Driving `pi` (OAuth & Gemini API Key) and `agy` Sessions
# ---------------------------------------------------------------------------


def _read_prompt(prompt_text: str | None, prompt_file: str | None) -> str:
    if prompt_file:
        return Path(prompt_file).read_text()
    if prompt_text:
        return prompt_text
    raise SystemExit("Must pass --prompt or --prompt-file")


def run_pi_session(
    profile: str,
    mode: str,
    prompt: str,
    *,
    cwd: str | None = None,
    model: str | None = None,
    timeout_s: int = 1800,
    json_mode: bool = False,
) -> dict[str, Any]:
    provider = "google-ai-ultra" if mode == "oauth" else "google"
    use_model = model or (DEFAULT_PI_OAUTH_MODEL if mode == "oauth" else DEFAULT_PI_API_MODEL)
    env = os.environ.copy()
    if mode == "oauth":
        pdir = PI_PROFILES_DIR / profile
        if not pdir.is_dir():
            return {"ok": False, "error": f"pi OAuth profile dir missing: {pdir}"}
    else:
        # API-key mode: resolve packed GOOGLE_GEMINI_API_KEY_<i> from ~/.env first (never printed!),
        # isolating agent dir under ~/.pi/api-profiles/<slot> so API sessions run concurrently with OAuth.
        secret = _resolve_env_gemini_api_key_secret(profile)
        if secret:
            env["GEMINI_API_KEY"] = secret
            pdir = PI_API_PROFILES_DIR / profile
            pdir.mkdir(parents=True, exist_ok=True)
        else:
            pdir = PI_PROFILES_DIR / profile
            kf = PI_API_KEYS_DIR / f"{profile}.key"
            if kf.is_file() and kf.stat().st_size > 10:
                env["GEMINI_API_KEY"] = kf.read_text().strip()
                pdir.mkdir(parents=True, exist_ok=True)
            elif not pdir.is_dir():
                return {"ok": False, "error": f"No GOOGLE_GEMINI_API_KEY_* in {ENV_FILE} or pi profile dir for '{profile}'"}
    cmd = [
        pi_bin(),
        "--agent-dir",
        str(pdir),
        "--provider",
        provider,
        "--model",
        use_model,
        "--no-session",
        "-p",
    ]
    if json_mode:
        cmd.extend(["--mode", "json"])
    cmd.append(prompt)
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout_s)
        dt = round(time.time() - t0, 2)
        combined = (r.stderr or "") + "\n" + (r.stdout or "")
        if r.returncode != 0 and QUOTA_ERR_RE.search(combined):
            svc_key = "pi-oauth" if mode == "oauth" else "pi-api-key"
            mark_cooldown(svc_key, profile, 1800, combined[-240:])
        return {
            "ok": r.returncode == 0,
            "service": "pi-oauth" if mode == "oauth" else "pi-api-key",
            "profile": profile,
            "model": use_model,
            "rc": r.returncode,
            "durationSec": dt,
            "stdoutTail": (r.stdout or "")[-2000:],
            "stderrTail": (r.stderr or "")[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "service": f"pi-{mode}", "profile": profile, "error": f"timeout after {timeout_s}s"}


def run_agy_session(
    profile: str,
    prompt: str,
    *,
    cwd: str | None = None,
    model: str | None = None,
    timeout_s: int = 1800,
    force: bool = False,
) -> dict[str, Any]:
    if not force:
        # Strict priority guard: do NOT burn commandline agy credits while pi-api-key or pi-oauth has credit!
        pi_profs = [probe_pi_profile(d) for d in list_profile_dirs(PI_PROFILES_DIR)]
        env_api = [s["slot"] for s in read_env_gemini_api_key_slots() if not s["cooledDown"]]
        avail_api = env_api + [p["profile"] for p in pi_profs if p["apiReady"] and not p["apiCooledDown"]]
        avail_oauth = [p["profile"] for p in pi_profs if p["oauthReady"] and not p["oauthCooledDown"]]
        if avail_api or avail_oauth or os.environ.get("GEMINI_API_KEY"):
            return {
                "ok": False,
                "refused": "priority_policy",
                "error": (
                    "Refused to spend Lane-B2 commandline `agy` quota while Lane-B1 `pi` credits remain "
                    f"(pi-api-key={avail_api}, pi-oauth={avail_oauth}). Exhaust pi API & 3P OAuth first "
                    "or pass --force to override."
                ),
            }
    pdir = AGY_PROFILES_DIR / profile
    if not pdir.is_dir():
        return {"ok": False, "error": f"agy profile dir missing: {pdir}"}
    use_model = model or DEFAULT_AGY_MODEL
    cmd = [
        agy_bin(),
        "--no-server",
        "--dangerously-skip-permissions",
        "--model",
        use_model,
        "--output-format",
        "json",
        "-p",
        prompt,
    ]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, env=agy_env(pdir), capture_output=True, text=True, timeout=timeout_s)
        dt = round(time.time() - t0, 2)
        combined = (r.stderr or "") + "\n" + (r.stdout or "")
        if r.returncode != 0 and QUOTA_ERR_RE.search(combined):
            mark_cooldown("agy", profile, 3600, combined[-240:])
        return {
            "ok": r.returncode == 0,
            "service": "agy",
            "profile": profile,
            "model": use_model,
            "rc": r.returncode,
            "durationSec": dt,
            "stdoutTail": (r.stdout or "")[-2000:],
            "stderrTail": (r.stderr or "")[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "service": "agy", "profile": profile, "error": f"timeout after {timeout_s}s"}


# ---------------------------------------------------------------------------
# 4. Priority-Ordered Multi-Resource Dispatcher
# ---------------------------------------------------------------------------


def cmd_dispatch(args: argparse.Namespace) -> int:
    jobs = json.loads(Path(args.jobs).read_text())
    if not isinstance(jobs, list) or not jobs:
        print("jobs file must be a non-empty JSON array of {prompt|promptFile, cwd?, id?}", file=sys.stderr)
        return 2

    survey = run_survey(live_web=not args.skip_web, live_agy_quota=True, live_colab=False)
    ps = survey["prioritySummary"]
    remaining = list(jobs)
    plan: list[dict[str, Any]] = []

    # Build BOTH parallel lanes simultaneously:
    #   Lane A (always active): all free Gemini Web UI slots (up to 15/Ultra account)
    #   Lane B (active AT THE SAME TIME in parallel with Lane A):
    #     - Stage B1: all ready pi-api-key + pi-oauth profiles concurrently until BOTH are exhausted
    #     - Stage B2: once B1 has 0 ready profiles, switch Lane B to parallel agy sessions (1 per account)
    lane_a_targets: list[dict[str, Any]] = []
    if not args.skip_web and ps["tier1_webUltraAccounts"] > 0:
        try:
            r = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "gemini_backend.py"), "list-free", "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if r.returncode == 0 and r.stdout.strip().startswith("["):
                for slot in json.loads(r.stdout):
                    lane_a_targets.append({"lane": "A_web", "target": slot.get("name")})
        except Exception:
            pass

    lane_b_targets: list[dict[str, Any]] = []
    for p in ps["tier2a_piApiKeyReady"]:
        lane_b_targets.append({"lane": "B1_pi-api-key", "service": "pi-api-key", "profile": p})
    for p in ps["tier2b_piOAuthReady"]:
        lane_b_targets.append({"lane": "B1_pi-oauth", "service": "pi-oauth", "profile": p})
    if not lane_b_targets and not survey["envGeminiApiKey"]:
        for p in ps["tier3_agyQuotaReady"]:
            lane_b_targets.append({"lane": "B2_agy", "service": "agy", "profile": p})

    # Interleave assignments across Lane A (Web UI) AND Lane B (pi API+OAuth, or agy once B1 exhausted)
    # AT THE SAME TIME so browser slots and parallel CLI/API sessions run concurrently from job #1!
    a_idx, b_idx = 0, 0
    b_cap = len(lane_b_targets) * max(1, args.max_queue_per_profile)
    while remaining:
        assigned_any = False
        if a_idx < len(lane_a_targets) and remaining:
            t = lane_a_targets[a_idx]
            a_idx += 1
            plan.append({**t, "tier": t["lane"], "job": remaining.pop(0)})
            assigned_any = True
        if b_idx < b_cap and lane_b_targets and remaining:
            t = lane_b_targets[b_idx % len(lane_b_targets)]
            b_idx += 1
            plan.append({**t, "tier": t["lane"], "job": remaining.pop(0)})
            assigned_any = True
        if not assigned_any:
            break

    print(
        json.dumps(
            {
                "planned": len(plan),
                "unassigned": len(remaining),
                "assignments": [
                    {
                        "tier": x["tier"],
                        "profile": x.get("profile") or x.get("target"),
                        "jobId": x["job"].get("id") or idx,
                    }
                    for idx, x in enumerate(plan)
                ],
            },
            indent=2,
        )
    )
    if args.dry_run:
        return 0

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.max_parallel)) as ex:
        futs = []
        for idx, item in enumerate(plan):
            job = item["job"]
            prompt = _read_prompt(job.get("prompt"), job.get("promptFile"))
            cwd = job.get("cwd") or args.cwd
            if item["tier"] == "A_web":
                # Hand off to gemini_backend.py claim/prompt
                tf = FLEET_STATE_DIR / f"dispatch_web_{int(time.time())}_{idx}.prompt.txt"
                tf.write_text(prompt)
                cmd = [
                    sys.executable,
                    str(SCRIPT_DIR / "gemini_backend.py"),
                    "prompt",
                    str(item["target"]),
                    "--file",
                    str(tf),
                    "--model",
                    "4 Neon",
                    "--effort",
                    "high",
                ]
                if args.project:
                    cmd.extend(["--project", args.project])
                futs.append(ex.submit(subprocess.run, cmd, capture_output=True, text=True, timeout=60))
            elif item.get("service") == "pi-api-key":
                futs.append(ex.submit(run_pi_session, item["profile"], "api-key", prompt, cwd=cwd))
            elif item.get("service") == "pi-oauth":
                futs.append(ex.submit(run_pi_session, item["profile"], "oauth", prompt, cwd=cwd))
            elif item.get("service") == "agy":
                futs.append(ex.submit(run_agy_session, item["profile"], prompt, cwd=cwd, force=True))
        for f in futs:
            res = f.result()
            if isinstance(res, subprocess.CompletedProcess):
                results.append({"ok": res.returncode == 0, "service": "web", "stdout": res.stdout[-500:]})
            else:
                results.append(res)
    print(json.dumps({"results": results}, indent=2))
    return 0 if all(r.get("ok") for r in results) else 1


# ---------------------------------------------------------------------------
# 5. Multi-Account Colab High-Mem (`hm`) Offload Farm (NON-PMU ONLY)
# ---------------------------------------------------------------------------


def _colab_list_sessions(profile_dir: Path) -> list[str]:
    r = subprocess.run(
        colab_base_cmd(profile_dir) + ["sessions"],
        env=colab_env(profile_dir),
        capture_output=True,
        text=True,
        timeout=25,
    )
    if r.returncode != 0:
        return []
    return re.findall(r"\[([^\]]+)\]", r.stdout or "")


def cmd_colab(args: argparse.Namespace) -> int:
    sub = args.colab_action
    profiles = list_profile_dirs(COLAB_PROFILES_DIR)
    if args.profile:
        profiles = [p for p in profiles if p.name == args.profile]
    if not profiles:
        print("No Colab profiles found under ~/.colab/profiles/. Run `fleet_resources.py login colab gemini0`.", file=sys.stderr)
        return 1

    if sub == "status":
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            rows = list(ex.map(lambda d: probe_colab_profile(d, live=True, resolve_email=args.resolve_emails), profiles))
        print(json.dumps(rows, indent=2))
        return 0

    if sub == "provision":
        target = args.count
        max_per = args.max_hm_per_acct
        created: list[dict[str, str]] = []
        refused: set[str] = set()
        existing_by_prof = {p.name: _colab_list_sessions(p) for p in profiles}
        round_idx = 0
        while len(created) < target and len(refused) < len(profiles):
            progressed = False
            for p in profiles:
                if len(created) >= target:
                    break
                if p.name in refused:
                    continue
                cur = existing_by_prof[p.name]
                if len(cur) >= max_per:
                    refused.add(p.name)
                    continue
                sname = f"{args.prefix}_{p.name}_{len(cur) + 1}"
                while sname in cur:
                    round_idx += 1
                    sname = f"{args.prefix}_{p.name}_{len(cur) + 1 + round_idx}"
                cmd = colab_base_cmd(p) + ["new", "-s", sname, "--high-mem"]
                if args.gpu:
                    cmd.extend(["--gpu", args.gpu])
                r = subprocess.run(cmd, env=colab_env(p), capture_output=True, text=True, timeout=120)
                if r.returncode == 0:
                    cur.append(sname)
                    created.append({"profile": p.name, "session": sname})
                    progressed = True
                else:
                    msg = (r.stderr + "\n" + r.stdout).strip()
                    if "allocation refused" in msg.lower() or "precondition failed" in msg.lower():
                        refused.add(p.name)
                    else:
                        print(f"[warn] {p.name} new {sname} failed: {msg[:200]}", file=sys.stderr)
                        refused.add(p.name)
            if not progressed:
                break
        print(json.dumps({"requested": target, "created": created, "fullProfiles": sorted(refused)}, indent=2))
        return 0 if created else 1

    if sub == "exec":
        if not args.profile or not args.session:
            print("colab exec requires --profile <name> and --session <name>", file=sys.stderr)
            return 2
        pdir = COLAB_PROFILES_DIR / args.profile
        script_body = Path(args.script).read_text() if args.script else (args.cmd or "")
        if not script_body.strip():
            print("colab exec requires --cmd or --script", file=sys.stderr)
            return 2
        if PMU_FORBIDDEN_RE.search(script_body):
            print(
                "REFUSED: Hardware-PMU benchmarks (`ZED_BENCH_REQUIRE_PMU=1`) must NEVER run on Colab "
                "(cloud containers lack hardware perf counters). Run PMU scaling on local unloaded Core 0.",
                file=sys.stderr,
            )
            return 2
        cell = "%%bash\nset -euo pipefail\n" + script_body.rstrip() + "\n"
        cmd = colab_base_cmd(pdir) + ["exec", "-s", args.session, "--timeout", str(args.timeout)]
        r = subprocess.run(cmd, input=cell, env=colab_env(pdir), capture_output=True, text=True, timeout=args.timeout + 30)
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode

    if sub == "reap":
        stopped: list[dict[str, Any]] = []
        for p in profiles:
            for sname in _colab_list_sessions(p):
                if args.session and sname != args.session:
                    continue
                r = subprocess.run(
                    colab_base_cmd(p) + ["stop", "-s", sname],
                    env=colab_env(p),
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                stopped.append({"profile": p.name, "session": sname, "ok": r.returncode == 0})
        print(json.dumps({"stopped": stopped}, indent=2))
        return 0

    return 2


def main() -> int:
    ap = argparse.ArgumentParser(description="Unified Multi-Resource Fleet Orchestrator (Web UI, pi OAuth/API, agy, Colab)")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_sv = sub.add_parser("survey", help="Mandatory startup survey across Web UI, pi OAuth, pi API key, agy, and Colab")
    p_sv.add_argument("--skip-web", action="store_true", help="Skip live Chrome quota query (use cached sessions)")
    p_sv.add_argument("--skip-agy-quota", action="store_true", help="Skip live `agy usage --json` calls")
    p_sv.add_argument("--skip-colab", action="store_true", help="Skip live `colab usage` calls")
    p_sv.add_argument("--resolve-colab-emails", action="store_true", help="Resolve Colab ADC emails via userinfo")
    p_sv.add_argument("--push-panel", action="store_true", help="Push live resource snapshot to mounted Fleet Control Panel")
    p_sv.add_argument("--json", action="store_true", help="Print JSON output")

    p_lg = sub.add_parser("login", help="Initialize isolated profile dir and run (or print) interactive login")
    p_lg.add_argument("service", choices=["agy", "pi-oauth", "pi-api-key", "colab"])
    p_lg.add_argument("profile", help="Profile directory name (e.g., gemini7, gemini8)")
    p_lg.add_argument("--email", help="Optional email hint stored in email.txt")
    p_lg.add_argument("--no-browser", action="store_true", help="Use headless/paste-URL OAuth flow")
    p_lg.add_argument("--print-only", action="store_true", help="Print the login command without running it")

    p_pi = sub.add_parser("run-pi", help="Run a non-interactive pi session via OAuth or Gemini API key")
    p_pi.add_argument("profile")
    p_pi.add_argument("--mode", choices=["oauth", "api-key"], required=True)
    p_pi.add_argument("--prompt")
    p_pi.add_argument("--prompt-file")
    p_pi.add_argument("--cwd")
    p_pi.add_argument("--model")
    p_pi.add_argument("--timeout", type=int, default=1800)
    p_pi.add_argument("--json-mode", action="store_true")

    p_agy = sub.add_parser("run-agy", help="Run an isolated commandline agy session (Tier-3 fallback)")
    p_agy.add_argument("profile")
    p_agy.add_argument("--prompt")
    p_agy.add_argument("--prompt-file")
    p_agy.add_argument("--cwd")
    p_agy.add_argument("--model", default=DEFAULT_AGY_MODEL)
    p_agy.add_argument("--timeout", type=int, default=1800)
    p_agy.add_argument("--force", action="store_true", help="Override Tier-2 pi-first priority guard")

    p_dp = sub.add_parser("dispatch", help="Priority-ordered job dispatcher (Web UI -> pi API+OAuth -> agy)")
    p_dp.add_argument("--jobs", required=True, help="JSON file containing list of job objects")
    p_dp.add_argument("--project", default=os.environ.get("GEMINI_PROJECT"))
    p_dp.add_argument("--cwd")
    p_dp.add_argument("--skip-web", action="store_true")
    p_dp.add_argument("--max-parallel", type=int, default=8)
    p_dp.add_argument("--max-queue-per-profile", type=int, default=2)
    p_dp.add_argument("--dry-run", action="store_true")

    p_cb = sub.add_parser("colab", help="Multi-account Colab high-mem offload farm (NON-PMU ONLY)")
    p_cb.add_argument("colab_action", choices=["status", "provision", "exec", "reap"])
    p_cb.add_argument("--profile", help="Target a single Colab profile (e.g., gemini0)")
    p_cb.add_argument("--session", help="Target session name for exec/reap")
    p_cb.add_argument("--count", type=int, default=5, help="Total high-mem VMs to provision across accounts")
    p_cb.add_argument("--max-hm-per-acct", type=int, default=DEFAULT_MAX_HM_PER_COLAB_ACCT)
    p_cb.add_argument("--prefix", default="hm", help="Session name prefix")
    p_cb.add_argument("--gpu", choices=["T4", "L4", "A100"], help="Optional GPU flag")
    p_cb.add_argument("--cmd", help="Bash command string for colab exec")
    p_cb.add_argument("--script", help="Bash script file for colab exec")
    p_cb.add_argument("--timeout", type=int, default=110)
    p_cb.add_argument("--resolve-emails", action="store_true")

    args = ap.parse_args()
    if args.subcmd == "survey":
        rep = run_survey(
            live_web=not args.skip_web,
            live_agy_quota=not args.skip_agy_quota,
            live_colab=not args.skip_colab,
            resolve_colab_emails=args.resolve_colab_emails,
        )
        if args.push_panel:
            panel_py = SCRIPT_DIR / "gemini_panel.py"
            if panel_py.is_file():
                subprocess.run([sys.executable, str(panel_py), "sync-resources"], check=False, timeout=25)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            print_survey_human(rep)
        return 0
    if args.subcmd == "login":
        return cmd_login(args)
    if args.subcmd == "run-pi":
        res = run_pi_session(
            args.profile,
            args.mode,
            _read_prompt(args.prompt, args.prompt_file),
            cwd=args.cwd,
            model=args.model,
            timeout_s=args.timeout,
            json_mode=args.json_mode,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "run-agy":
        res = run_agy_session(
            args.profile,
            _read_prompt(args.prompt, args.prompt_file),
            cwd=args.cwd,
            model=args.model,
            timeout_s=args.timeout,
            force=args.force,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.subcmd == "dispatch":
        return cmd_dispatch(args)
    if args.subcmd == "colab":
        return cmd_colab(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
