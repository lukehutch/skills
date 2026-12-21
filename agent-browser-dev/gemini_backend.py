#!/usr/bin/env python3
"""Direct-to-server Gemini Web backend controller (100% zero-tab API via single hub tab, zero focus stealing).

Why this replaces all DOM/tab automation:
  - Gemini Web (`boq_gemini-web-uiserver`) streams live turn execution over GraphQL subscriptions.
  - Using ONE single tab on `https://gemini.google.com` (which permanently hosts the Fleet Control Panel
    visualizer and NEVER navigates away!), every operation across ALL logged-in `/u/<K>/` accounts runs
    directly via same-origin `fetch()` API calls with zero minified JS symbols:
      * `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeSubscription`
        (`graphqlSubscriptionChatTransportSubscription`, auto-discovered by operation name) + pure
        wire-format Protobuf `x-goog-ext-525001261-bin` routing header:
          - Starts new Task (`FEATURE_MODE_REMY`) conversations, sends follow-up prompts/resumes, AND
            approves Computer Use permission cards (`remyConfirmationCard` -> `"Allow"`, while
            refusing Google Drive/Workspace connector dialogs) — ALL at explicit `4 Neon High`
            (`MODE_CATEGORY_PRO` + `THINKING_LEVEL_EXTENDED`), which the Web UI hides in Task mode!
      * `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery`
        (`SavedConversationPageQuery`, `ChatLayoutSurfaceBootstrapQuery`, `useModelPreferenceMutationMutation`,
         `graphqlSubscriptionChatTransportStopMutation`, `getUsageInfo`):
          - Verifies server-recorded `modelAttributionName` & `thinkingLevel`, inspects pending approval
            cards before approving, and checks account quotas.
      * `hNvQHb` (ListConversationTurns), `NkpXw` (AbortGeneration), `MaZiqc` (ListConversations),
        `MyzX6c` (CheckGxuBudget): authoritative turn status, step counts, abort, and `.zip` URLs.
      * `fetch(dlUrl + "&authuser=" + K, {credentials: "include"})`: direct `.zip` downloads.
  - Zero tab navigation, zero DOM clicking, zero popups, zero focus stealing, zero minified JS symbols.
"""

import argparse
import base64
import fcntl
import json
import os
import pathlib
import re
import subprocess
import sys
import time

SESSION = os.environ.get("GEMINI_BROWSER_SESSION", "gemini-pool")
DEFAULT_MODEL = os.environ.get("GEMINI_DEFAULT_MODEL", "4 Neon")
DEFAULT_EFFORT = os.environ.get("GEMINI_DEFAULT_EFFORT", "high")
MAX_WORKERS_PER_ACCOUNT = 15  # Google hard server limit: "You have too many tasks running (limit: 15)."

# Verified stable GraphQL persisted-query defaults (auto-healed dynamically from live JS bundles
# by stable operation name whenever Google deploys a new frontend build).
DEFAULT_GQL_SIGS = {
    "graphqlSubscriptionChatTransportSubscription": "2/TuqDNXXqnYeYeh6SWK6QD+owxLqW6rLKrsaI/YPcUrY=",
    "graphqlSubscriptionChatTransportStopMutation": "2/JhL8GIbdRGuC0vQBPDR5QO8bf0j8tbEVB0TOzsiOOFU=",
    "SavedConversationPageQuery": "2/LMLpXt9Plf5XO4SZRSSJyXKABuQmXGIPvCB6K5Bb91E=",
    "useModelPreferenceMutationMutation": "2/XYxmSxFeZgKMh2zJPBJl8f7iRaphxaHJk7xpXlk8IIM=",
    "ChatLayoutSurfaceBootstrapQuery": "2/Y5KNGiBon8k8KuszLa/F18U51B7Px/FSuxoRQ4CgpRc=",
    "useDeleteConversationMutation": "2/tdJ4zFa8opZfTfpdLPEa9x9Vwqp+aFSZ7H8xsdLhj84=",
}

PROJECT_HEADER_RE = re.compile(r"^\s*#\s*Project:\s*([A-Za-z0-9][A-Za-z0-9._-]{0,31})\b", re.I)


def sanitize_project_name(project: str | None) -> str | None:
    if project is None:
        return None
    p = str(project).strip()
    if not p:
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", p):
        raise ValueError(f"Invalid project name {project!r}: use 1-32 chars of [A-Za-z0-9._-]")
    return p


def extract_project_from_text(text: str | None) -> str | None:
    if not text:
        return None
    for line in str(text).splitlines()[:5]:
        s = line.strip()
        if not s:
            continue
        m = PROJECT_HEADER_RE.match(s)
        return m.group(1) if m else None
    return None


def ensure_project_header(text: str, project: str | None) -> str:
    proj = sanitize_project_name(project)
    if not proj:
        return text
    existing = extract_project_from_text(text)
    if existing:
        if existing.lower() != proj.lower():
            raise RuntimeError(
                f"PROJECT_HEADER_MISMATCH: prompt starts with '# Project: {existing}' but watcher/command project is '{proj}'"
            )
        return text
    return f"# Project: {proj}\n\n{text.lstrip()}"

GQL_HELPER_JS = r"""
  window.__zedGqlXsrf = window.__zedGqlXsrf || {};
  window.__zedGqlSigs = window.__zedGqlSigs || (() => {
    try {
      const s = sessionStorage.getItem('__zedGqlSigs_v1');
      if (s) return JSON.parse(s);
    } catch (_) {}
    return {};
  })();
  const DEFAULT_GQL_SIGS = {
    graphqlSubscriptionChatTransportSubscription: '2/TuqDNXXqnYeYeh6SWK6QD+owxLqW6rLKrsaI/YPcUrY=',
    graphqlSubscriptionChatTransportStopMutation: '2/JhL8GIbdRGuC0vQBPDR5QO8bf0j8tbEVB0TOzsiOOFU=',
    SavedConversationPageQuery: '2/LMLpXt9Plf5XO4SZRSSJyXKABuQmXGIPvCB6K5Bb91E=',
    useModelPreferenceMutationMutation: '2/XYxmSxFeZgKMh2zJPBJl8f7iRaphxaHJk7xpXlk8IIM=',
    ChatLayoutSurfaceBootstrapQuery: '2/Y5KNGiBon8k8KuszLa/F18U51B7Px/FSuxoRQ4CgpRc=',
    useDeleteConversationMutation: '2/tdJ4zFa8opZfTfpdLPEa9x9Vwqp+aFSZ7H8xsdLhj84=',
  };
  function getGqlSig(opName) {
    return window.__zedGqlSigs[opName] || DEFAULT_GQL_SIGS[opName] || null;
  }
  async function discoverGqlSig(opName) {
    const esc = opName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re1 = new RegExp('id:\\s*[`"\'](2/[^`"\']+)[`"\'][\\s\\S]{0,220}name:\\s*[`"\']' + esc + '[`"\']');
    const re2 = new RegExp('name:\\s*[`"\']' + esc + '[`"\'][\\s\\S]{0,220}id:\\s*[`"\'](2/[^`"\']+)[`"\']');
    const urls = new Set();
    try {
      for (const e of performance.getEntriesByType('resource')) {
        if (e.name && /\.js(\?|$)/.test(e.name) && e.name.includes('gstatic.com')) urls.add(e.name);
      }
      for (const s of document.querySelectorAll('script[src]')) {
        if (s.src && s.src.includes('gstatic.com')) urls.add(s.src);
      }
    } catch (_) {}
    const checked = new Set();
    const queue = [...urls];
    let scanned = 0;
    while (queue.length > 0 && scanned < 60) {
      const u = queue.shift();
      if (!u || checked.has(u)) continue;
      checked.add(u);
      scanned++;
      try {
        const resp = await fetch(u, { signal: AbortSignal.timeout(10000) });
        if (!resp.ok) continue;
        const txt = await resp.text();
        const m = txt.match(re1) || txt.match(re2);
        if (m) {
          window.__zedGqlSigs[opName] = m[1];
          try { sessionStorage.setItem('__zedGqlSigs_v1', JSON.stringify(window.__zedGqlSigs)); } catch (_) {}
          return m[1];
        }
        // Enqueue lazy chunk imports referenced by entry bundles (zero minified names, only filenames)
        if (scanned <= 12) {
          const base = u.slice(0, u.lastIndexOf('/') + 1);
          for (const cm of txt.matchAll(/\.\/((?:graphqlSubscriptionChatTransport|SavedConversationSurface|ChatLayoutSurface|shared-[0-9a-f]+|chat-[A-Za-z0-9_-]+|app-core-[A-Za-z0-9_-]+)[A-Za-z0-9_-]*\.js)/g)) {
            const nu = base + cm[1];
            if (!checked.has(nu)) queue.push(nu);
          }
        }
      } catch (_) {}
    }
    return DEFAULT_GQL_SIGS[opName] || null;
  }
  async function getGqlXsrf(acct, force = false) {
    const c = window.__zedGqlXsrf[acct];
    if (!force && c?.tok && (Date.now() - c.ts) < 600000) return c.tok;
    const resp = await fetch(`/u/${acct}/_/BardChatUi/graphql/xsrfToken`, {
      credentials: 'same-origin',
      redirect: 'manual',
      signal: AbortSignal.timeout(12000),
    });
    if (resp.type === 'opaqueredirect') throw new Error('SORRY_REDIRECT');
    const tok = (await resp.text()).trim();
    if (!tok) throw new Error(`empty_xsrf_u${acct}`);
    window.__zedGqlXsrf[acct] = { tok, ts: Date.now() };
    return tok;
  }
  async function gqlExecuteQuery(acct, opName, variables) {
    let sig = getGqlSig(opName);
    let xsrf = await getGqlXsrf(acct, false);
    for (let attempt = 0; attempt < 2; attempt++) {
      const resp = await fetch(`/u/${acct}/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery`, {
        method: 'POST',
        credentials: 'same-origin',
        redirect: 'manual',
        headers: {
          'Accept': 'application/json',
          'Content-Type': 'application/json',
          'X-Framework-XSRF-Token': xsrf,
        },
        body: JSON.stringify({ querySignature: sig, variables }),
        signal: AbortSignal.timeout(15000),
      });
      if (resp.type === 'opaqueredirect') throw new Error('SORRY_REDIRECT');
      if ((resp.status === 400 || resp.status === 403) && attempt === 0) {
        xsrf = await getGqlXsrf(acct, true);
        continue;
      }
      const txt = await resp.text();
      let parsed = null;
      try { parsed = JSON.parse(txt.replace(/^\)\]\}'\s*/, '')); } catch (_) {}
      const body = Array.isArray(parsed) ? parsed[0] : parsed;
      const errMsg = JSON.stringify(body?.errors || '');
      if (attempt === 0 && /persisted|signature|unknown query/i.test(errMsg)) {
        const fresh = await discoverGqlSig(opName);
        if (fresh && fresh !== sig) { sig = fresh; continue; }
      }
      return { status: resp.status, ok: resp.ok, body, raw: txt.slice(0, 600) };
    }
    return { status: 0, ok: false, body: null, raw: 'retry_exhausted' };
  }
  function resolveModelAndEffort(modelStr, effortStr) {
    const m = String(modelStr || '4 Neon').trim().toLowerCase();
    let modeCategory = 'MODE_CATEGORY_PRO';
    let modeCategoryEnum = 3;
    if (m.includes('carbon') || m.includes('ultra')) {
      modeCategory = 'MODE_CATEGORY_ULTRA';
      modeCategoryEnum = 8;
    } else if (m.includes('hydrogen') || m.includes('fast')) {
      modeCategory = 'MODE_CATEGORY_FAST';
      modeCategoryEnum = 1;
    } else if (m.includes('auto') || m.includes('lite')) {
      modeCategory = 'MODE_CATEGORY_FLASH_LITE';
      modeCategoryEnum = 6;
    }
    const e = String(effortStr || 'high').trim().toLowerCase();
    // Note: THINKING_LEVEL_DEEP_THINK is silently clamped down to THINKING_LEVEL_STANDARD (Low)
    // by Google's server on MODE_CATEGORY_PRO (4 Neon), so 'xhigh'/'high'/'extended'/'max' all map
    // cleanly to THINKING_LEVEL_EXTENDED (enum 2 -> server-verified "4 Neon High", true maximum).
    let thinkingLevel = 'THINKING_LEVEL_EXTENDED';
    let thinkingLevelEnum = 2;
    if (e === 'medium' || e === 'med') {
      thinkingLevel = 'THINKING_LEVEL_MEDIUM';
      thinkingLevelEnum = 4;
    } else if (e === 'low' || e === 'standard') {
      thinkingLevel = 'THINKING_LEVEL_STANDARD';
      thinkingLevelEnum = 1;
    }
    return { modeCategory, modeCategoryEnum, thinkingLevel, thinkingLevelEnum };
  }
  function encodeBardAppMetadataBin(modeCategoryEnum, thinkingLevelEnum, buildLabel, tz) {
    const out = [];
    const pushVarint = (n) => {
      let v = n >>> 0;
      while (v > 0x7f) { out.push((v & 0x7f) | 0x80); v >>>= 7; }
      out.push(v);
    };
    const pushFieldVarint = (num, val) => { pushVarint((num << 3) | 0); pushVarint(val); };
    const enc = new TextEncoder();
    const pushFieldBytes = (num, bytes) => {
      pushVarint((num << 3) | 2);
      pushVarint(bytes.length);
      for (const b of bytes) out.push(b);
    };
    const makeVarintField = (num, val) => {
      const a = [];
      let t = (num << 3) | 0;
      while (t > 0x7f) { a.push((t & 0x7f) | 0x80); t >>>= 7; }
      a.push(t);
      let v = val >>> 0;
      while (v > 0x7f) { a.push((v & 0x7f) | 0x80); v >>>= 7; }
      a.push(v);
      return a;
    };
    const makeBytesField = (num, bytes) => {
      const a = [];
      let t = (num << 3) | 2;
      while (t > 0x7f) { a.push((t & 0x7f) | 0x80); t >>>= 7; }
      a.push(t);
      let l = bytes.length >>> 0;
      while (l > 0x7f) { a.push((l & 0x7f) | 0x80); l >>>= 7; }
      a.push(l);
      for (const b of bytes) a.push(b);
      return a;
    };
    pushFieldVarint(1, 1);
    pushFieldBytes(7, enc.encode('en'));
    // Packed supported header capabilities (exact wire-format match with BardApplicationMetadata)
    pushFieldBytes(9, new Uint8Array([4, 33, 22, 5, 6, 8, 16, 19, 20, 38, 41, 50]));
    pushFieldVarint(15, modeCategoryEnum);
    pushFieldVarint(16, thinkingLevelEnum);
    const uuid = (crypto?.randomUUID ? crypto.randomUUID().toUpperCase() : '6C6593B8-3B86-4FC2-8747-1CEAEE5335F1');
    pushFieldBytes(17, enc.encode(uuid));
    const bl = buildLabel || window.WIZ_global_data?.cfb2h || 'boq_gemini-web-uiserver_20261217.05_p0';
    const f18_5 = makeVarintField(1, 3);
    const f18 = [...makeBytesField(1, enc.encode(bl)), ...makeBytesField(5, f18_5)];
    pushFieldBytes(18, new Uint8Array(f18));
    const tzName = tz || (Intl?.DateTimeFormat?.()?.resolvedOptions?.()?.timeZone) || 'America/Denver';
    pushFieldBytes(28, enc.encode(tzName));
    const f29 = [...makeVarintField(1, 1), ...makeVarintField(5, 1)];
    pushFieldBytes(29, new Uint8Array(f29));
    let bin = '';
    for (const b of out) bin += String.fromCharCode(b);
    return btoa(bin).replace(/=+$/, '');
  }
  async function gqlSendTaskTurn({ acct, convId, text, model, effort, isConfirmation }) {
    const cfg = resolveModelAndEffort(model, effort);
    let sig = getGqlSig('graphqlSubscriptionChatTransportSubscription');
    let xsrf = await getGqlXsrf(acct, false);
    const metaBin = encodeBardAppMetadataBin(cfg.modeCategoryEnum, cfg.thinkingLevelEnum);
    const reqObj = {
      interfaceLocale: { languageCode: 'en' },
      enableTokenStreaming: true,
      disableQuiz: false,
      clientCapabilities: [
        'AST',
        'SIMPLIFIED_CONVERSATION_TURN_CONTRACT',
        'MULTI_MODE_PICKER',
        'UPDATE_ACTION_ROW_OPTIONS',
        'REMY_CONFIRMATION_BOOKING_CARD',
      ],
      requestedModeCategory: cfg.modeCategory,
      requestedThinkingLevel: cfg.thinkingLevel,
      smartModelSelectionEnabled: false,
      isFirstRequestAfterManualPickerOverride: true,
      userSelectedFeatureMode: 'FEATURE_MODE_REMY',
      isAgentChat: true,
      query: { text },
    };
    if (convId) {
      reqObj.conversationContinuationIdentifiers = { conversationId: convId.startsWith('c_') ? convId : ('c_' + convId) };
    }
    if (isConfirmation) {
      reqObj.isConfirmationResponse = true;
    }
    for (let attempt = 0; attempt < 2; attempt++) {
      const ctrl = new AbortController();
      const hardTimer = setTimeout(() => ctrl.abort(), 20000);
      try {
        const resp = await fetch(`/u/${acct}/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeSubscription`, {
          method: 'POST',
          credentials: 'same-origin',
          redirect: 'manual',
          headers: {
            'x-goog-ext-525001261-bin': metaBin,
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'X-Framework-XSRF-Token': xsrf,
          },
          body: JSON.stringify({
            querySignature: sig,
            variables: { input: { request: reqObj } },
          }),
          signal: ctrl.signal,
        });
        if (resp.type === 'opaqueredirect') {
          clearTimeout(hardTimer);
          return { ok: false, blocked: 'sorry_redirect' };
        }
        if ((resp.status === 400 || resp.status === 403) && attempt === 0) {
          clearTimeout(hardTimer);
          xsrf = await getGqlXsrf(acct, true);
          continue;
        }
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        let chunks = 0;
        let gotRouted = false, gotStreaming = false, gotRunning = false;
        let outConvId = convId ? convId.replace(/^c_/, '') : null;
        let outReqId = null;
        const t0 = Date.now();
        while (Date.now() - t0 < 17000) {
          const { value, done } = await reader.read();
          if (value) {
            chunks++;
            const chunkTxt = dec.decode(value, { stream: true });
            buf += chunkTxt;
            if (chunkTxt.includes('"ROUTED"')) gotRouted = true;
            if (chunkTxt.includes('"STREAMING"')) gotStreaming = true;
            if (chunkTxt.includes('GOAL_STATUS_RUNNING') || chunkTxt.includes('modelThoughtSummary')) gotRunning = true;
            if (!outConvId) {
              const mc = buf.match(/"conversationId"\s*:\s*"c_([0-9a-f]+)"/);
              if (mc) outConvId = mc[1];
            }
            if (!outReqId) {
              const mr = buf.match(/"requestId"\s*:\s*"(r_[0-9a-f]+)"/);
              if (mr) outReqId = mr[1];
            }
          }
          if (done || gotRunning || (gotStreaming && chunks >= 4 && buf.length > 10000)) break;
        }
        try { reader.cancel(); } catch (_) {}
        clearTimeout(hardTimer);
        if (attempt === 0 && /persisted|signature|unknown query/i.test(buf)) {
          const fresh = await discoverGqlSig('graphqlSubscriptionChatTransportSubscription');
          if (fresh && fresh !== sig) { sig = fresh; continue; }
        }
        const hasErrors = /"errors"\s*:\s*\[/.test(buf);
        return {
          ok: resp.ok && !hasErrors && (gotRunning || gotStreaming || gotRouted),
          status: resp.status,
          chunks,
          gotRouted,
          gotStreaming,
          gotRunning,
          convId: outConvId,
          reqId: outReqId,
          requestedModeCategory: cfg.modeCategory,
          requestedThinkingLevel: cfg.thinkingLevel,
          errSnippet: (hasErrors || !(gotRunning || gotStreaming || gotRouted)) ? buf.slice(0, 600) : null,
        };
      } catch (e) {
        clearTimeout(hardTimer);
        return { ok: false, err: String(e) };
      }
    }
    return { ok: false, err: 'retry_exhausted' };
  }
"""
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
STATE_DIR = pathlib.Path(
    os.environ.get("GEMINI_FLEET_STATE_DIR")
    or (pathlib.Path.home() / ".cache" / "gemini-web-fleet")
).expanduser()
ROSTER_FILE = STATE_DIR / "gemini_bus_roster.json"
SESSIONS_FILE = STATE_DIR / "gemini_backend_sessions.json"
STATE_FILE = STATE_DIR / "gemini_backend_state.json"
POOL_LOCK_FILE = STATE_DIR / "gemini_pool.lock"
STATE_LOCK_FILE = STATE_DIR / "gemini_fleet_state.lock"


class _StateLock:
    """Process-wide exclusive flock protecting shared fleet sessions & state JSON across concurrent agy watchers."""

    def __init__(self) -> None:
        self._fp = None

    def __enter__(self) -> "_StateLock":
        _ensure_state_dir()
        self._fp = open(STATE_LOCK_FILE, "a+")
        fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._fp is not None:
            try:
                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
            finally:
                self._fp.close()
                self._fp = None


def state_lock() -> _StateLock:
    return _StateLock()


def _ensure_state_dir() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(STATE_DIR, 0o700)
    except OSError:
        pass


def ab_eval(js: str, timeout: int = 45, retries: int = 2) -> object:
    _ensure_state_dir()
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with open(POOL_LOCK_FILE, "a+") as lock_f:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
                try:
                    raw = subprocess.check_output(
                        ["agent-browser", "--session", SESSION, "eval", js],
                        text=True,
                        stderr=subprocess.STDOUT,
                        timeout=timeout,
                    ).strip()
                finally:
                    fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            val = json.loads(raw)
            if isinstance(val, str) and (val.startswith("{") or val.startswith("[")):
                try:
                    return json.loads(val)
                except Exception:
                    return val
            return val
        except subprocess.CalledProcessError as exc:
            out = (exc.output or "").strip()
            last_err = RuntimeError(f"ab_eval rc={exc.returncode}: {out[:300]}")
            msg = out
            if attempt < retries and (
                "Execution context was destroyed" in msg
                or "Inspected target navigated" in msg
                or "Cannot find context" in msg
                or "Target closed" in msg
            ):
                time.sleep(2.5)
                continue
            raise last_err from None
        except Exception as exc:
            last_err = exc
            msg = str(exc)
            if attempt < retries and (
                "Execution context was destroyed" in msg
                or "Inspected target navigated" in msg
                or "Cannot find context" in msg
                or "Target closed" in msg
            ):
                time.sleep(2.5)
                continue
            raise
    assert last_err is not None
    raise last_err


def check_hub_and_sorry_gate(wait_reload_secs: float = 15.0) -> dict:
    """Wait cleanly if u0 is mid-reload, and fail-closed on google.com/sorry redirects without hammering."""
    deadline = time.time() + wait_reload_secs
    while True:
        try:
            st = ab_eval(
                """(async () => {
                  const info = {
                    href: location.href,
                    origin: location.origin,
                    ready: document.readyState,
                    hasWiz: !!window.WIZ_global_data?.SNlM0e,
                  };
                  if (location.hostname.includes('google.com') && location.pathname.startsWith('/sorry')) {
                    return JSON.stringify({ ...info, blocked: 'sorry_page' });
                  }
                  if (location.origin !== 'https://gemini.google.com') {
                    return JSON.stringify({ ...info, blocked: 'wrong_origin' });
                  }
                  if (document.readyState !== 'complete' || !window.WIZ_global_data?.SNlM0e) {
                    return JSON.stringify({ ...info, reloading: true });
                  }
                  return JSON.stringify({ ...info, ok: true });
                })()""",
                timeout=20,
            )
            if isinstance(st, dict):
                if st.get("ok") or st.get("blocked"):
                    return st
        except Exception as exc:
            if time.time() >= deadline:
                return {"blocked": "eval_error", "err": str(exc)}
        if time.time() >= deadline:
            return {"blocked": "reload_timeout"}
        time.sleep(1.5)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {"convs": {}, "acked": {}, "updatedTs": 0}


def save_state(st: dict) -> None:
    _ensure_state_dir()
    st["updatedTs"] = int(time.time())
    tmp = STATE_FILE.with_name(f"{STATE_FILE.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(st, indent=2, sort_keys=True))
    tmp.replace(STATE_FILE)


def load_sessions_raw() -> list[dict]:
    """Read raw worker slot records from SESSIONS_FILE (preserving free slots with convId=None)."""
    if SESSIONS_FILE.exists():
        try:
            data = json.loads(SESSIONS_FILE.read_text())
            out = []
            for entry in data.get("sessions", []):
                if not isinstance(entry, dict) or "acct" not in entry:
                    continue
                acct = int(entry["acct"])
                raw_cid = entry.get("convId")
                cid = str(raw_cid).replace("c_", "", 1) if raw_cid else None
                name = str(entry.get("name") or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_slot"))
                proj = sanitize_project_name(entry.get("project")) if cid else None
                out.append({"name": name, "acct": acct, "convId": cid, "project": proj})
            return out
        except Exception:
            pass
    return []


def save_sessions_raw(entries: list[dict]) -> None:
    """Atomically write worker slot records to SESSIONS_FILE (call inside state_lock())."""
    _ensure_state_dir()
    cleaned = []
    seen_names: set[tuple[int, str]] = set()
    for e in sorted(entries, key=lambda x: (int(x["acct"]), str(x["name"]))):
        acct = int(e["acct"])
        cid = str(e["convId"]).replace("c_", "", 1) if e.get("convId") else None
        name = str(e.get("name") or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_slot"))
        if (acct, name) in seen_names:
            continue
        seen_names.add((acct, name))
        proj = sanitize_project_name(e.get("project")) if cid else None
        rec: dict = {"name": name, "acct": acct, "convId": cid}
        if proj:
            rec["project"] = proj
        else:
            rec["project"] = None
        cleaned.append(rec)
    tmp = SESSIONS_FILE.with_name(f"{SESSIONS_FILE.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps({"sessions": cleaned}, indent=2) + "\n")
    tmp.replace(SESSIONS_FILE)


def load_tracked_conversations(
    project: str | None = None,
    include_free: bool = False,
) -> list[dict]:
    """Load worker slots from SESSIONS_FILE (authoritative) merged with any legacy ROSTER_FILE tabs.

    - Active worker slot: `convId` is non-empty, optional `project` (`None` = unnamed).
    - Free worker slot: `convId` is `None` and `project` is `None` (no active Gemini session;
      ready to be claimed by any agy watcher/session).
    - When `project` is specified: returns ONLY active workers owned by `project` (unless
      `include_free=True`, which also appends unnamed free slots).
    """
    want_proj = sanitize_project_name(project)
    by_name: dict[tuple[int, str], dict] = {}
    seen_cids: set[tuple[int, str]] = set()

    for entry in load_sessions_raw():
        acct = int(entry["acct"])
        name = str(entry["name"])
        cid = entry.get("convId")
        proj = entry.get("project")
        item = {
            "name": name,
            "acct": acct,
            "convId": cid,
            "project": proj,
            "url": f"https://gemini.google.com/u/{acct}/app/{cid}" if cid else None,
            "source": "headless",
        }
        by_name[(acct, name)] = item
        if cid:
            seen_cids.add((acct, cid))

    if ROSTER_FILE.exists():
        try:
            roster = json.loads(ROSTER_FILE.read_text())
            for entry in roster.get("tabs", []):
                url = str(entry.get("url") or "")
                m = re.match(r"^https://gemini\.google\.com/u/(\d+)/app/([0-9a-f]+)", url)
                if m:
                    acct, cid = int(m.group(1)), m.group(2)
                    name = str(entry.get("name") or f"u{acct}_{cid[:6]}")
                    if (acct, cid) not in seen_cids and (acct, name) not in by_name:
                        by_name[(acct, name)] = {
                            "name": name,
                            "acct": acct,
                            "convId": cid,
                            "project": sanitize_project_name(entry.get("project")),
                            "url": f"https://gemini.google.com/u/{acct}/app/{cid}",
                            "source": "tab",
                        }
                        seen_cids.add((acct, cid))
        except Exception:
            pass

    items: list[dict] = []
    for it in by_name.values():
        is_free = not it.get("convId")
        if is_free:
            if include_free:
                items.append(it)
            continue
        if want_proj is not None and it.get("project") != want_proj:
            continue
        items.append(it)
    items.sort(key=lambda x: (x["acct"], x["name"]))
    return items


def list_free_slots(acct: int | None = None, include_unnamed_idle: bool = True) -> list[dict]:
    """Return ONLY unnamed workers eligible to be claimed by any agy instance.

    Strictly refuses any worker carrying a non-empty `project` name.
    """
    st = load_state()
    convs = st.get("convs", {})
    out: list[dict] = []
    for entry in load_sessions_raw():
        if acct is not None and int(entry["acct"]) != int(acct):
            continue
        if entry.get("project"):
            continue
        cid = entry.get("convId")
        if not cid:
            out.append({**entry, "freeReason": "no_active_session"})
        elif include_unnamed_idle:
            c = convs.get(f"{entry['acct']}:{cid}", {})
            if c.get("kind") in (None, "", "DONE_ACKED", "DONE_WAIT", "IDLE", "FREE", "UNKNOWN"):
                out.append({**entry, "freeReason": f"unnamed_{c.get('kind') or 'idle'}"})
    out.sort(key=lambda x: (int(x["acct"]), str(x["name"])))
    return out


def assert_project_ownership(
    tgt: dict,
    project: str | None,
    *,
    allow_claim_unnamed: bool = False,
    force: bool = False,
) -> None:
    """Fail closed if a watcher/command for `project` attempts to touch a worker owned by another project."""
    if force or not project:
        return
    want = sanitize_project_name(project)
    owner = sanitize_project_name(tgt.get("project"))
    if owner and owner != want:
        raise RuntimeError(
            f"PROJECT_OWNERSHIP_CONFLICT: worker {tgt.get('name')} belongs to project '{owner}', "
            f"refused for project '{want}'."
        )
    if not owner and not allow_claim_unnamed:
        raise RuntimeError(
            f"PROJECT_OWNERSHIP_UNCLAIMED: worker {tgt.get('name')} is unnamed; claim it first for '{want}'."
        )


def sync_from_panel() -> dict:
    """Sync newly provisioned workers from Fleet Panel localStorage (`zed_fleet_panel_v2`) into SESSIONS_FILE."""
    try:
        raw = ab_eval(
            """(() => {
              const s = localStorage.getItem('zed_fleet_panel_v2');
              if (!s) return JSON.stringify({ ok: false, reason: 'no_storage' });
              const d = JSON.parse(s);
              const out = [];
              for (const v of Object.values(d.sessions || {})) {
                if (v && (v.convId || v.name)) {
                  out.push({
                    name: v.name,
                    acct: Number(v.acct),
                    convId: v.convId ? String(v.convId).replace(/^c_/, '') : null,
                    project: v.convId && v.project ? String(v.project) : null,
                  });
                }
              }
              return JSON.stringify({ ok: true, sessions: out });
            })()""",
            timeout=15,
        )
    except Exception as exc:
        return {"ok": False, "err": str(exc)}
    if not isinstance(raw, dict) or not raw.get("ok"):
        return raw if isinstance(raw, dict) else {"ok": False}

    with state_lock():
        existing = load_sessions_raw()
        by_name = {(int(e["acct"]), str(e["name"])): e for e in existing}
        by_cid = {(int(e["acct"]), str(e["convId"])): e for e in existing if e.get("convId")}
        added = []
        for entry in raw.get("sessions") or []:
            acct = int(entry["acct"])
            cid = str(entry["convId"]) if entry.get("convId") else None
            name = str(entry.get("name") or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_slot"))
            proj = sanitize_project_name(entry.get("project")) if cid else None
            if (acct, name) not in by_name and (not cid or (acct, cid) not in by_cid):
                rec = {"name": name, "acct": acct, "convId": cid, "project": proj}
                existing.append(rec)
                by_name[(acct, name)] = rec
                if cid:
                    by_cid[(acct, cid)] = rec
                added.append(rec)
        if added:
            save_sessions_raw(existing)
    return {"ok": True, "added": added, "total": len(existing)}


def resolve_target(spec: str, *, include_free: bool = True) -> dict:
    items = load_tracked_conversations(include_free=include_free)
    for it in items:
        cid = it.get("convId")
        if it["name"] == spec or (cid and (cid == spec or f"c_{cid}" == spec)):
            return it
    m = re.match(r"^(?:https://gemini\.google\.com)?/u/(\d+)/app/([0-9a-f]+)", spec)
    if m:
        acct, cid = int(m.group(1)), m.group(2)
        return {"name": f"u{acct}_{cid[:6]}", "acct": acct, "convId": cid, "project": None}
    m2 = re.match(r"^(\d+):([0-9a-f]+)$", spec)
    if m2:
        acct, cid = int(m2.group(1)), m2.group(2)
        return {"name": f"u{acct}_{cid[:6]}", "acct": acct, "convId": cid, "project": None}
    raise SystemExit(f"Unknown conversation target: {spec}")


ACCOUNT_CTX_HELPER_JS = r"""
  window.__zedAcctCtx = window.__zedAcctCtx || (() => {
    try {
      const raw = sessionStorage.getItem('__zedAcctCtxCache_v1');
      if (raw) {
        const obj = JSON.parse(raw);
        if (obj && typeof obj === 'object') return obj;
      }
    } catch (_) {}
    return {};
  })();
  function saveAcctCtxCache() {
    try { sessionStorage.setItem('__zedAcctCtxCache_v1', JSON.stringify(window.__zedAcctCtx)); } catch (_) {}
  }
  async function ensureAcctCtx(acct, forceRefresh = false) {
    const cached = window.__zedAcctCtx[acct];
    if (!forceRefresh && cached?.at && (!cached.ts || (Date.now() - cached.ts) < 14400000)) return cached;
    if (acct === 0 && !forceRefresh && window.WIZ_global_data?.SNlM0e) {
      window.__zedAcctCtx[0] = {
        acct: 0,
        at: window.WIZ_global_data.SNlM0e,
        bl: window.WIZ_global_data.cfb2h,
        fsid: window.WIZ_global_data.FdrFJe,
        ts: Date.now(),
      };
      saveAcctCtxCache();
      return window.__zedAcctCtx[0];
    }
    const resp = await fetch(`/u/${acct}/app`, {
      credentials: 'include',
      redirect: 'manual',
      signal: AbortSignal.timeout(12000),
    });
    if (resp.type === 'opaqueredirect') {
      throw new Error('SORRY_REDIRECT');
    }
    const html = await resp.text();
    const mAt = html.match(/"SNlM0e":"([^"]+)"/) || html.match(/"([A-Za-z0-9_-]{20,}:\d{13})"/);
    const mBl = html.match(/"cfb2h":"([^"]+)"/) || html.match(/"(boq_(?:assistant-bard-web-server|gemini-web-uiserver)_[^"]+)"/);
    const mSid = html.match(/"FdrFJe":"([^"]+)"/) || html.match(/"(-?\d{16,20})"/);
    const ctx = {
      acct,
      at: mAt ? mAt[1] : null,
      bl: mBl ? mBl[1] : (window.WIZ_global_data?.cfb2h || null),
      fsid: mSid ? mSid[1] : null,
      httpStatus: resp.status,
      ts: Date.now(),
    };
    if (ctx.at) {
      window.__zedAcctCtx[acct] = ctx;
      saveAcctCtxCache();
    }
    return ctx;
  }

  async function batchRpc(acct, rpcid, innerArr, sourcePath) {
    let ctx = await ensureAcctCtx(acct, false);
    if (!ctx?.at) return { status: 0, err: 'no_at', parsed: null, raw: '' };
    const runOnce = async (c) => {
      const sp = sourcePath || `/u/${acct}/app`;
      const url = `/u/${acct}/_/BardChatUi/data/batchexecute?rpcids=${encodeURIComponent(rpcid)}&source-path=${encodeURIComponent(sp)}&bl=${encodeURIComponent(c.bl)}&f.sid=${encodeURIComponent(c.fsid)}&hl=en&_reqid=${Math.floor(100000 + Math.random() * 800000)}&rt=c`;
      const freq = JSON.stringify([[[rpcid, JSON.stringify(innerArr), null, "generic"]]]);
      const body = `f.req=${encodeURIComponent(freq)}&at=${encodeURIComponent(c.at)}&`;
      const resp = await fetch(url, {
        method: 'POST',
        credentials: 'include',
        redirect: 'manual',
        headers: { 'content-type': 'application/x-www-form-urlencoded;charset=UTF-8' },
        body,
        signal: AbortSignal.timeout(12000),
      });
      if (resp.type === 'opaqueredirect') {
        throw new Error('SORRY_REDIRECT');
      }
      if (resp.status === 429) {
        throw new Error('HTTP_429');
      }
      const text = await resp.text();
      return { status: resp.status, text };
    };
    let res = await runOnce(ctx);
    if (res.status === 400 || res.status === 401 || res.status === 403) {
      ctx = await ensureAcctCtx(acct, true);
      if (ctx?.at) res = await runOnce(ctx);
    }
    let parsed = null;
    for (const line of res.text.split('\n')) {
      if (line.startsWith('[[')) {
        try {
          for (const entry of JSON.parse(line)) {
            if (Array.isArray(entry) && entry[0] === 'wrb.fr' && entry[1] === rpcid && typeof entry[2] === 'string') {
              parsed = JSON.parse(entry[2]);
            }
          }
        } catch (_) {}
      }
    }
    return { status: res.status, parsed, rawLen: res.text.length, err: res.status >= 400 ? `http_${res.status}` : null };
  }
"""


def backend_scan(items: list[dict] | None = None, spacing_ms: int = 1200) -> list[dict]:
    if items is None:
        items = load_tracked_conversations()
    items = [it for it in items if it.get("convId")]
    if not items:
        return []
    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    # Partition by account and scan all accounts concurrently via Promise.all inside each
    # chunk while keeping gentle `spacing_ms` pacing *within* each individual account.
    # Cuts a 60-worker scan across 8 accounts from ~40s to ~4-5s without raising per-account RPS!
    by_acct: dict[int, list[dict]] = {}
    for it in items:
        by_acct.setdefault(int(it["acct"]), []).append(it)
    accts_sorted = sorted(by_acct.keys())
    max_per_acct_chunk = max(1, min(6, int(12000 // max(spacing_ms, 250))))
    max_acct_len = max((len(v) for v in by_acct.values()), default=0)
    all_results: list[dict] = []
    for chunk_start in range(0, max_acct_len, max_per_acct_chunk):
        chunk_by_acct = {
            str(a): by_acct[a][chunk_start : chunk_start + max_per_acct_chunk]
            for a in accts_sorted
            if chunk_start < len(by_acct[a])
        }
        if not chunk_by_acct:
            continue
        js = f"""(async () => {{
{ACCOUNT_CTX_HELPER_JS}
  const byAcct = {json.dumps(chunk_by_acct)};
  const scanOneAcct = async (list) => {{
    const out = [];
    for (let i = 0; i < list.length; i++) {{
      const item = list[i];
      try {{
        const r = await batchRpc(item.acct, 'hNvQHb', [`c_${{item.convId}}`, 1, null, 1, [0], [4], null, 1], `/u/${{item.acct}}/app/${{item.convId}}`);
        const t = r.parsed?.[0]?.[0];
        if (!t) {{
          out.push({{ ...item, status: r.status, err: r.err || 'no_turn' }});
        }} else {{
          const cand = t?.[3]?.[0]?.[0];
          const respText = cand?.[1]?.[0] || '';
          const promptHead = String(t?.[2]?.[0]?.[0] || '').slice(0, 160);
          const steps = cand?.[37]?.[1];
          const stepCount = Array.isArray(steps) ? steps.length : 0;
          const lastStep = stepCount > 0 ? String(steps[stepCount - 1]?.[6] || steps[stepCount - 1]?.[0]?.[0] || '').trim() : '';
          const rawTurn = JSON.stringify(t);
          const dlUrls = [...new Set(rawTurn.match(/https:\\/\\/contribution\\.usercontent\\.google\\.com\\/download[^"\\\\]+/g) || [])]
            .map(u => u.replace(/\\\\u003d/g, '=').replace(/\\\\u0026/g, '&'));
          const zipNames = [...new Set(rawTurn.match(/[A-Za-z0-9._-]+\\.zip/g) || [])].filter(z => !z.startsWith('u003d'));
          const hasApprovalCard = /remyConfirmationCard|action_card_content|hand\\s+off\\s+tasks\\s+to\\s+gemini|are\\s+you\\s+sure\\s+you\\s+want\\s+to\\s+proceed/i.test(rawTurn);
          const isFailedTurn = /responseFailed|something\\s+went\\s+wrong|try\\s+again\\s+later|can['’]?t\\s+respond\\s+right\\s+now|resource\\s+has\\s+been\\s+exhausted/i.test(rawTurn);
          const tsSec = Array.isArray(t?.[4]) ? t[4][0] : null;
          out.push({{
            name: item.name,
            acct: item.acct,
            convId: item.convId,
            project: item.project || null,
            promptHead,
            status: r.status,
            respId: t?.[0]?.[1] || null,
            candId: cand?.[0] || null,
            candState: cand?.[8] || null,
            tsSec,
            respLen: respText.length,
            stepCount,
            lastStep: lastStep.slice(0, 120),
            respTail: respText.slice(-500).replace(/\\s+/g, ' '),
            dlUrls,
            zipNames: zipNames.slice(0, 6),
            hasApprovalCard,
            isFailedTurn,
          }});
        }}
      }} catch (e) {{
        out.push({{ ...item, err: String(e) }});
      }}
      if (i + 1 < list.length) {{
        await new Promise(res => setTimeout(res, {int(spacing_ms)}));
      }}
    }}
    return out;
  }};
  const batches = await Promise.all(Object.values(byAcct).map(scanOneAcct));
  return JSON.stringify(batches.flat());
}})()"""
        data = ab_eval(js, timeout=60)
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected backend_scan chunk output: {str(data)[:200]}")
        # Fail closed immediately if Google /sorry or rate-limit appears mid-scan
        sorry_hits = [r for r in data if "SORRY_REDIRECT" in str(r.get("err") or "") or "HTTP_429" in str(r.get("err") or "") or r.get("status") == 429]
        if sorry_hits:
            raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps({'blocked': 'sorry_or_429_mid_scan', 'sample': sorry_hits[0]})}")
        fetch_errs = sum(1 for r in data if "Failed to fetch" in str(r.get("err") or ""))
        all_results.extend(data)
        if fetch_errs >= max(2, len(data) // 2):
            recheck = check_hub_and_sorry_gate(wait_reload_secs=5.0)
            if not recheck.get("ok"):
                raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(recheck)}")
        if chunk_start + max_per_acct_chunk < max_acct_len:
            time.sleep(max(0.15, spacing_ms / 1000.0))

    all_results.sort(key=lambda r: str(r.get("name") or ""))
    return all_results


APPROVAL_TAIL_RE = re.compile(
    r"are\s+you\s+sure\s+you\s+want\s+to\s+proceed\s+with\s+this\s+action\?"
    r"|googleusercontent\.com/action_card_content/"
    r"|hand\s+off\s+tasks\s+to\s+gemini"
    r"|remyConfirmationCard",
    re.I,
)

EMPTY_WORKSPACE_RE = re.compile(
    r"workspace\s+is\s+(?:still\s+)?empty"
    r"|empty\s+workspace\s+and\s+no\s+assigned"
    r"|no\s+persisted\s+[^.]*\s+checkout,\s+branch,\s+or\s+task\s+specification"
    r"|provide\s+the\s+task\s+(?:specification|details)\s+(?:or\s+target\s+track\s+)?to\s+begin",
    re.I,
)

RESUME_TAIL_RE = re.compile(
    r"(?:(?:reply|send|say)\s+(?:with\s+)?(?:a\s+(?:\w+\s+){0,2})?(?:\([^)]*\)\s*)?[\*\"'`]*(?:to\s+)?(?:continue|resume|try\s+again)[\*\"'`]*"
    r"|(?:from|on)\s+(?:the|this|your)\s+persisted\s+workspace"
    r"|sandbox\s+vm\s+enter(?:ed|ing)\s+a\s+stopped\s+state"
    r"|resume\s+directly\s+from"
    r"|pick\s+up\s+(?:right|immediately|directly)\s+from"
    r"|fresh\s+sandbox\s+session"
    r"|fresh\s+(?:shell\s+)?vm\s+session"
    r"|so\s+a\s+fresh\s+(?:shell\s+)?(?:vm|sandbox)"
    r"|sandbox\s+session\s+pause"
    r"|report\s+the\s+sandbox\s+status"
    r"|reply\s+once\s+the\s+sandbox"
    r"|recreated\)\s+and\s+I\s+will"
    r"|(?:package|packaging|deliver|delivering|surface|present|presenting|output)\s+(?:the\s+downloadable\s+)?`?[A-Za-z0-9._-]*\.zip`?\s*(?:\(|\.$|$|archive|containing|in\s+the\s+next\s+turn)"
    r"|into\s+the\s+downloadable\s+`?[A-Za-z0-9._-]*\.zip`?"
    r"|to\s+resume\s+(?:your\s+)?work"
    r"|attached\s+via\s+a\s+display\s+chip"
    r"|`?[A-Za-z0-9._-]+\.zip`?\s+packaging"
    r"|restarting\s+your\s+session\s+to\s+resume"
    r"|final\s+`?\.zip`?\s+packaging"
    r"|(?:send\s+a\s+|with\s+a\s+)?(?:short|quick|brief)\s+follow-?up"
    r"|reply\s+with\s+a\s+(?:short|quick|brief)?\s*(?:prompt|message|reply)"
    r"|wake\s+the\s+sandbox"
    r"|once\s+the\s+(?:sandbox(?:\s+vm)?|u?vm|environment|session)\s+(?:is\s+back|resets|restarts|recovers)"
    r"|recreat(?:e|ed|ing)\s+(?:the\s+|your\s+)?(?:sandbox|u?vm|session\s+environment)"
    r"|rebooting\s+your\s+(?:workspace|terminal|sandbox)\s+environment"
    r"|in\s+a\s+new\s+run\s+or\s+reply"
    r"|waking\s+your\s+environment"
    r"|spotting\s+system\s+storage\s+limits\s+to\s+reset"
    r"|sandbox\s+infrastructure\s+(?:failure|stop|error|reset)"
    r"|valid\s+sandbox\s+alternatives"
    r"|(?:output|produce)\s+the\s+clickable\s+`?[A-Za-z0-9._-]+\.zip`?"
    r"|(?:zip|package|bundle)\s+`?BASE_COMMIT\.txt`?"
    r"|git\s+apply\s+--check\s+(?:changes\.patch)?"
    r"|gemini\s+can['’]?t\s+respond\s+right\s+now"
    r"|something\s+went\s+wrong"
    r"|try\s+again(?:\s+later)?\.?"
    r"|click\s+[\*\"'`]?(?:resume|continue|try\s+again)[\*\"'`]?"
    r"|resource\s+has\s+been\s+exhausted)",
    re.I,
)

DISK_FULL_RE = re.compile(
    r"(?:no\s+space\s+left\s+on\s+device"
    r"|enospc"
    r"|disk\s+(?:exhaustion|shortage|full|space\s+(?:shortage|limit|is\s+exhausted))"
    r"|exhausted\s+vm\s+disk\s+space"
    r"|out\s+of\s+(?:disk\s+)?space"
    r"|free\s+inodes"
    r"|/dev/vdb[^\n]{0,80}(?:100%|48\s*k|0\s*(?:b|k|m|bytes?)\s*(?:avail|free))"
    r"|clearing\s+space\s+on\s+your\s+(?:disk|device)"
    r"|free(?:ing)?\s+(?:up\s+)?(?:disk\s+)?space"
    r"|system\s+storage\s+details)",
    re.I,
)

PID_EXHAUST_RE = re.compile(
    r"(?:errno\s*11"
    r"|resource\s+temporarily\s+unavailable"
    r"|hitting\s+its\s+process\s+limit"
    r"|process\s+limit"
    r"|pid\s+exhaustion"
    r"|pids\.max"
    r"|fork:\s*retry"
    r"|cannot\s+fork)",
    re.I,
)


def build_account_janitor_prompt(acct: int) -> str:
    """Build an allowlist-guarded shared-VM disk + PID janitor prompt for account `acct`.

    Protects EVERY live session on `acct` across ALL projects (`zed`, `pnp`, untagged)
    by reading `load_sessions_raw()` so another agy instance's active checkouts are NEVER touched.
    """
    entries = load_sessions_raw()
    live_cids = sorted({str(e["convId"]) for e in entries if int(e.get("acct", -1)) == int(acct) and e.get("convId")})
    allow_csv = " ".join(f"c_{c}" for c in live_cids)
    return (
        f"URGENT SHARED-VM DISK & PID JANITOR (run FIRST on account u{acct} before continuing your task): "
        "The shared sandbox container (`/working_dir` `/dev/vdb` 20 GiB / ~471k inodes + container `pids.max` process limit) "
        "hit disk/inode exhaustion OR `[Errno 11] Resource temporarily unavailable` PID exhaustion because completed/released "
        "conversations (`c_<deadConvId>`), stray background build/test/sleep processes, unused git worktrees, and old build "
        "trees were left behind. Execute this SAFE, ALLOWLIST-GUARDED cleanup right now:\n"
        "1. Print BEFORE stats: `ps -e --no-headers | wc -l; ps -eo pid,ppid,etime,comm,args | head -n 40; df -h / /working_dir && df -hi /working_dir && du -sh /working_dir/* /working_dir/.[!.]* 2>/dev/null | sort -hr | head -n 35`\n"
        f"2. EXACT live-session allowlist across ALL projects on u{acct} (NEVER delete these dirs, nor `.mbx`, `.cargo`, `.tmp`, `.zed_shared_bin`):\n"
        f"   `LIVE_ALLOW=\" {allow_csv} \"`\n"
        "3. Safely clear stray/orphan PIDs FIRST (NEVER kill PID 1, your own shell/subshell, or the sandbox shell daemon):\n"
        "   Inspect `/proc/[0-9]*/cwd` and `ps -eo pid,etimes,comm,args`: terminate (`kill -TERM`, then `kill -KILL` after 2s) ONLY stray/orphan `cargo`, `rustc`, `rust-lld`, `zedc`, `sleep`, `tail`, or `watch` processes whose `/proc/$pid/cwd` points into a dead `c_*` directory NOT in `$LIVE_ALLOW`, OR stuck orphaned `sleep`/`tail` pollers with `etimes > 600`.\n"
        "4. Safely reclaim disk space & inodes:\n"
        "   a) Remove legacy pre-`mbx` shared target dirs: `rm -rf --one-file-system --preserve-root=all /working_dir/.zed_shared_target /working_dir/.zed_shared_target_* /working_dir/.shared_target* 2>/dev/null || true`\n"
        "   b) Delete ONLY orphaned `/working_dir/c_*` directories whose basename is NOT in `$LIVE_ALLOW` AND has no active process cwd in `/proc/[0-9]*/cwd` (`rm -rf --one-file-system --preserve-root=all \"$d\"`). Also remove non-dot, non-`$LIVE_ALLOW` stale checkout dirs or old `.zip` files directly under `/working_dir` with no active `/proc` cwd and no files modified in the last 30 min (`-mmin -30`).\n"
        "   c) Inside `/working_dir/c_*`, delete ONLY stale `build/cargo/doc`, `target/doc`, `build/cov`, `target/llvm-cov-target`, and `target/debug/incremental` dirs with no files modified in the last 10 min (rustdoc HTML trees consume ~50,000 inodes each!). Also remove redundant `/working_dir/.cargo/registry/cache/*.crate` (>60m), prune stale git worktrees (`git worktree prune`) in idle checkouts, `/working_dir/.tmp/*` (>30m), and `/tmp/rustc*`, `/tmp/zed_aot_*`, `/tmp/*.profraw` (>20m).\n"
        "   d) Persist the multi-project allowlist (`mkdir -p /working_dir/.mbx/bin && printf '%s\\n' $LIVE_ALLOW | awk 'NF' > /working_dir/.mbx/live_allowlist.txt`), tighten & run `MBX_CACHE_DIR=/working_dir/.mbx/cache MBX_GC_MAX_TOTAL_SIZE=1.5GiB MBX_GC_MIN_FREE_SIZE=8GiB /working_dir/.mbx/bin/mbx gc || true` (NEVER delete `/working_dir/.mbx` itself!), and if `scripts/sandbox_mbx_env.sh` is present, `source scripts/sandbox_mbx_env.sh` so the persistent 90s `/working_dir/.mbx/bin/vm-disk-watchdog.sh` background guard is active.\n"
        "   e) If `/working_dir` still has `< 6 GiB` free or `< 150,000` free inodes, remove `build/cargo` / `target` inside idle (no file modified in last 20 min, no active proc) `$LIVE_ALLOW` checkouts (`mbx` restores them in seconds via hardlinks).\n"
        "5. Print AFTER stats: `ps -e --no-headers | wc -l; df -h / /working_dir && df -hi /working_dir && du -sh /working_dir/* /working_dir/.[!.]* 2>/dev/null | sort -hr | head -n 25`\n"
        "6. Immediately proceed with your assigned task: use `git clone --depth 50` if cloning fresh, `source scripts/sandbox_mbx_env.sh`, immediately `rm -rf build/cargo/doc` after `cargo doc`, immediately `rm -rf build/cov` after coverage, immediately remove & prune any detached verification git worktree (`git worktree remove --force <wt> && git worktree prune`), and AFTER verifying & writing the `.zip` deliverable outside the repo dir, delete all no-longer-needed resources (`mbx_cleanup_after_zip` for one-off sessions so build trees + checkout are removed and ONLY the shared Mr. Boxington cache `/working_dir/.mbx` remains; or `mbx_cleanup_after_zip --keep-build` ONLY if the prompt explicitly told you to keep the build tree for session reuse). Do NOT stop to ask for confirmation."
    )


DEFAULT_CONTINUE_PROMPT = os.environ.get(
    "GEMINI_CONTINUE_PROMPT",
    "Continue right from your persisted workspace without resetting prior work. "
    "MR. BOXINGTON (`mbx`) MULTI-PROJECT SHARED-VM BUILD & DISK PROTOCOL (CRITICAL — all sibling sessions across one or more projects on this account share ONE ~7.8 GiB / 0-swap / ~20 GiB XFS ~471k-inode VM): "
    "(1) For Rust/C/C++ builds, source `scripts/sandbox_mbx_env.sh` if present in your repo (or `/working_dir/.mbx/sandbox_mbx_env.sh`) so ALL projects on this VM share the ONE machine-wide `mbx` v2.2.0 scheduler (`MBX_CACHE_DIR=/working_dir/.mbx/cache`, `MBX_SCHEDULER=true`, `MBX_SCHEDULER_CPUS=2`, `MBX_SCHEDULER_MEMORY=3.5GiB`, `MBX_SCHEDULER_PRESSURE=true`, `MBX_SCHEDULER_TESTS=true`, `MBX_GC_MAX_TOTAL_SIZE=2GiB`, `MBX_GC_MIN_FREE_SIZE=7GiB`, `MBX_GC_INTERVAL=30s`, `MBX_RESTORE_HARDLINK=true`, `MBX_STORE_HARDLINK=true`, `MBX_SHARE_WORKSPACE_ROOT=true`) while isolating per-project shims/views (NEVER delete `/working_dir/.mbx` or sibling active checkouts). If cloning fresh, always use `git clone --depth 50`. Immediately delete `build/cargo/doc` right after `cargo doc` passes (~50k inodes!) and `build/cov` right after `cargo llvm-cov` passes (~5 GiB!). "
    "(2) Finish all remaining implementation, formatting, lint, test, coverage, and benchmark verification gates. "
    "AFTER all verification passes, run `git fetch --depth 50 origin main && git rebase origin/main` (recording exact BASE_COMMIT); "
    "if there are any merge conflicts or colliding upstream edits, resolve them and re-run all verification gates until clean on latest origin/main. "
    "Verify forward & reverse `git apply --check changes.patch` on a clean detached worktree, IMMEDIATELY remove that detached worktree and run `git worktree prune`, write the downloadable `.zip` archive (`BASE_COMMIT.txt`, `changes.patch`, `REPORT.md`, `verification_logs.txt`, "
    "and any required coverage/benchmark summaries) outside the repo directory, and IMMEDIATELY delete all resources you no longer need: unless your original prompt explicitly asked you to keep the build tree in place for session reuse (`mbx_cleanup_after_zip --keep-build`), treat this as a one-off session and remove all unused worktrees, build/cov/target trees, temp scratch, and your checkout directory (`mbx_cleanup_after_zip` / `zed_cleanup_repo_after_zip`), keeping ONLY the shared Mr. Boxington cache (`/working_dir/.mbx`) if using Rust. Do NOT stop to ask for confirmation.",
)


def classify_and_update_state(scan: list[dict], zombie_mins: float = 10.0, zero_step_zombie_mins: float = 5.0) -> list[dict]:
    with state_lock():
        st = load_state()
        convs = st.setdefault("convs", {})
        acked = st.setdefault("acked", {})
        reg = load_sessions_raw()
        reg_by_cid = {(int(e["acct"]), str(e["convId"])): e for e in reg if e.get("convId")}
        reg_changed = False
        now = int(time.time())
        enriched = []
        for r in scan:
            if not r.get("convId"):
                continue
            key = f"{r['acct']}:{r['convId']}"
            prev = convs.get(key, {})
            ack_info = acked.get(key, {})
            reg_entry = reg_by_cid.get((int(r["acct"]), str(r["convId"])))
            detected_proj = extract_project_from_text(r.get("promptHead"))
            proj = sanitize_project_name(
                r.get("project")
                or (reg_entry.get("project") if reg_entry else None)
                or detected_proj
                or prev.get("project")
            )
            if reg_entry is not None and proj and not reg_entry.get("project"):
                reg_entry["project"] = proj
                reg_changed = True

            resp_id = r.get("respId")
            step_count = int(r.get("stepCount") or 0)
            last_step = str(r.get("lastStep") or "")
            cand_state = r.get("candState")
            prev_step_count = prev.get("stepCount")
            changed = (
                prev.get("respId") != resp_id
                or prev_step_count is None
                or int(prev_step_count) != step_count
                or str(prev.get("lastStep") or "") != last_step
                or prev.get("candState") != cand_state
            )
            last_change_ts = now if changed else int(prev.get("lastChangeTs") or now)
            first_seen_ts = int(prev.get("firstSeenTs") or now)
            if prev.get("respId") != resp_id:
                first_seen_ts = now
            silent_secs = now - last_change_ts
            if step_count == 0 and not last_step and prev.get("respId") == resp_id:
                silent_secs = max(silent_secs, now - first_seen_ts)
            age_secs = (now - int(r["tsSec"])) if r.get("tsSec") else (now - first_seen_ts)
            is_acked = bool(resp_id and ack_info.get("respId") == resp_id)
            has_dl = bool(r.get("dlUrls"))
            resp_tail = str(r.get("respTail") or "")
            wants_approval = (not has_dl) and (
                bool(r.get("hasApprovalCard"))
                or bool(APPROVAL_TAIL_RE.search(resp_tail))
            )
            empty_mid_run_stop = (not has_dl) and (not is_acked) and int(r.get("respLen") or 0) == 0 and step_count > 0
            wants_resume = (not has_dl) and (not wants_approval) and (
                empty_mid_run_stop
                or bool(r.get("isFailedTurn"))
                or bool(RESUME_TAIL_RE.search(resp_tail))
                or bool(RESUME_TAIL_RE.search(last_step))
            )
            if r.get("err"):
                # Preserve previous live state across a single transient fetch/no_turn glitch
                if prev.get("kind") in ("LIVE", "DONE+DL", "DONE_APPROVAL", "DONE_RESUME", "DONE_ACKED") and int(prev.get("errStreak") or 0) < 2:
                    kind = str(prev["kind"])
                    resp_id = prev.get("respId")
                    cand_state = prev.get("candState")
                    step_count = int(prev.get("stepCount") or 0)
                    last_step = str(prev.get("lastStep") or "")
                    err_streak = int(prev.get("errStreak") or 0) + 1
                else:
                    kind = "ERROR"
                    err_streak = int(prev.get("errStreak") or 0) + 1
            elif cand_state == [2]:
                err_streak = 0
                if has_dl and not is_acked:
                    kind = "DONE+DL"
                elif wants_approval:
                    kind = "DONE_APPROVAL"
                elif (not has_dl) and bool(EMPTY_WORKSPACE_RE.search(resp_tail)):
                    kind = "DONE_EMPTY"
                elif wants_resume:
                    kind = "DONE_RESUME"
                elif is_acked:
                    kind = "DONE_ACKED"
                else:
                    kind = "DONE_WAIT"
            elif cand_state == [1]:
                err_streak = 0
                thresh = (zero_step_zombie_mins if step_count == 0 else zombie_mins) * 60.0
                if silent_secs >= thresh:
                    kind = "ZOMBIE"
                else:
                    kind = "LIVE"
            else:
                err_streak = int(prev.get("errStreak") or 0) + 1
                kind = str(prev.get("kind") or "UNKNOWN") if prev.get("kind") and err_streak < 2 else "UNKNOWN"

            convs[key] = {
                "name": r["name"],
                "acct": r["acct"],
                "convId": r["convId"],
                "project": proj,
                "respId": resp_id,
                "candState": cand_state,
                "stepCount": step_count,
                "lastStep": last_step,
                "lastChangeTs": last_change_ts,
                "firstSeenTs": first_seen_ts,
                "lastPollTs": now,
                "errStreak": err_streak,
                "kind": kind,
            }
            item = dict(r)
            item["project"] = proj
            item["respId"] = resp_id
            item["candState"] = cand_state
            item["stepCount"] = step_count
            item["lastStep"] = last_step
            item["lastChangeTs"] = last_change_ts
            item["kind"] = kind
            item["isAcked"] = is_acked
            item["silentSecs"] = silent_secs
            item["ageSecs"] = age_secs
            enriched.append(item)
        save_state(st)
        if reg_changed:
            save_sessions_raw(reg)
    return enriched


def backend_download(target: dict, dest_dir: str, ack: bool = False) -> dict:
    scan = backend_scan([target], spacing_ms=50)
    if not scan or not scan[0].get("dlUrls"):
        return {"ok": False, "error": "no_download_url", "scan": scan[0] if scan else None}
    rec = scan[0]
    acct = rec["acct"]
    dl_url = rec["dlUrls"][-1]
    if "authuser=" not in dl_url:
        dl_url = dl_url + (("&" if "?" in dl_url else "?") + f"authuser={acct}")
    fallback_name = (rec["zipNames"][0] if rec.get("zipNames") else f"{rec['name']}.zip")
    js = f"""(async () => {{
      const resp = await fetch({json.dumps(dl_url)}, {{ credentials: 'include' }});
      if (!resp.ok) return JSON.stringify({{ ok: false, status: resp.status }});
      const cd = resp.headers.get('content-disposition') || '';
      const buf = new Uint8Array(await resp.arrayBuffer());
      let bin = '';
      for (let i = 0; i < buf.length; i += 0x8000) {{
        bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      }}
      return JSON.stringify({{ ok: true, status: resp.status, bytes: buf.length, cd, b64: btoa(bin) }});
    }})()"""
    res = ab_eval(js, timeout=90)
    if not isinstance(res, dict) or not res.get("ok"):
        return {"ok": False, "error": res, "acct": acct, "name": rec["name"]}
    raw_bytes = base64.b64decode(res["b64"])
    m = re.search(r'filename="?([^";]+)"?', str(res.get("cd") or ""))
    mq = re.search(r'[?&]filename=([^&]+)', dl_url)
    if m:
        fname = os.path.basename(m.group(1))
    elif mq:
        import urllib.parse
        fname = os.path.basename(urllib.parse.unquote(mq.group(1)))
    else:
        fname = os.path.basename(fallback_name)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, fname)
    with open(dest, "wb") as f:
        f.write(raw_bytes)
    if ack and rec.get("respId"):
        mark_acked(rec["acct"], rec["convId"], rec["respId"], rec["name"])
    elif rec.get("respId"):
        broadcast_panel_sync({
            "type": "ACK",
            "acct": rec["acct"],
            "convId": rec["convId"],
            "respId": rec["respId"],
            "name": rec["name"],
        })
    return {"ok": True, "name": rec["name"], "acct": acct, "respId": rec.get("respId"), "dest": dest, "bytes": len(raw_bytes)}


def backend_abort(target: dict, resp_id: str | None = None, verify: bool = True) -> dict:
    if not resp_id:
        scan = backend_scan([target], spacing_ms=50)
        if not scan or not scan[0].get("respId"):
            return {"ok": False, "error": "missing_resp_id", "scan": scan[0] if scan else None}
        resp_id = scan[0]["respId"]
    acct = target["acct"]
    cid = target["convId"]
    js = f"""(async () => {{
{ACCOUNT_CTX_HELPER_JS}
  const ab = await batchRpc({acct}, 'NkpXw', [[`c_{cid}`, {json.dumps(resp_id)}], [""]], `/u/{acct}/app/{cid}`);
  return JSON.stringify({{ ok: ab.status === 200, abortStatus: ab.status, respId: {json.dumps(resp_id)} }});
}})()"""
    try:
        res = ab_eval(js, timeout=22, retries=0)
    except Exception as exc:
        return {"ok": False, "error": str(exc), "respId": resp_id}
    if not isinstance(res, dict):
        return {"ok": False, "raw": res}
    if verify and res.get("ok"):
        time.sleep(1.5)
        try:
            ck_js = f"""(async () => {{
{ACCOUNT_CTX_HELPER_JS}
  const ck = await batchRpc({acct}, 'hNvQHb', [`c_{cid}`, 1, null, 1, [0], [4], null, 1], `/u/{acct}/app/{cid}`);
  const t = ck.parsed?.[0]?.[0];
  const cand = t?.[3]?.[0]?.[0];
  return JSON.stringify({{ status: ck.status, respId: t?.[0]?.[1] || null, candState: cand?.[8] || null }});
}})()"""
            res["after"] = ab_eval(ck_js, timeout=22, retries=0)
        except Exception as exc:
            res["after"] = {"error": str(exc)}
    return res


def broadcast_panel_sync(payload: dict) -> None:
    """Zero-focus same-origin BroadcastChannel notification to the live Fleet Control Panel."""
    try:
        ab_eval(
            f"(() => {{ try {{ const c = new BroadcastChannel('zed_fleet_sync_v1'); c.postMessage({json.dumps(payload)}); c.close(); return true; }} catch (_) {{ return false; }} }})()",
            timeout=8,
            retries=0,
        )
    except Exception:
        pass


def mark_acked(acct: int, conv_id: str, resp_id: str, name: str = "") -> None:
    with state_lock():
        st = load_state()
        st.setdefault("acked", {})[f"{acct}:{conv_id}"] = {
            "name": name,
            "respId": resp_id,
            "ackedTs": int(time.time()),
        }
        save_state(st)
    broadcast_panel_sync({"type": "ACK", "acct": acct, "convId": conv_id, "respId": resp_id, "name": name})


def backend_delete_conversation(acct: int, conv_id: str) -> dict:
    """Delete a Gemini conversation via official GraphQL `useDeleteConversationMutation` (zero tabs/DOM)."""
    cid = str(conv_id).replace("c_", "", 1)
    js = f"""(async () => {{
{GQL_HELPER_JS}
  const res = await gqlExecuteQuery({int(acct)}, 'useDeleteConversationMutation', {{
    request: {{ conversationId: 'c_' + {json.dumps(cid)} }},
  }});
  const present = !!res?.body?.data?.deleteConversation?._isPresent;
  return JSON.stringify({{ ok: !!(res?.ok && (present || !res?.body?.errors)), status: res?.status, present, errors: res?.body?.errors || null }});
}})()"""
    try:
        res = ab_eval(js, timeout=25, retries=1)
        return res if isinstance(res, dict) else {"ok": False, "raw": res}
    except Exception as exc:
        return {"ok": False, "err": str(exc)}


def backend_release_workers(
    targets: list[dict],
    *,
    project: str | None = None,
    delete_remote: bool = True,
    force: bool = False,
) -> list[dict]:
    """Close/delete active Gemini sessions on finished workers and release their slots back to the unnamed FREE pool.

    Once released (`convId=None`, `project=None`), any agy instance can claim the worker and start a fresh session.
    """
    proj = sanitize_project_name(project)
    results: list[dict] = []
    for tgt in targets:
        acct = int(tgt["acct"])
        name = str(tgt["name"])
        cid = tgt.get("convId")
        try:
            assert_project_ownership(tgt, proj, allow_claim_unnamed=True, force=force)
        except Exception as exc:
            results.append({"name": name, "acct": acct, "ok": False, "error": str(exc)})
            continue

        abort_res = None
        del_res = None
        if cid and delete_remote:
            try:
                pre = backend_scan([tgt], spacing_ms=50)
                if pre and pre[0].get("candState") == [1]:
                    abort_res = backend_abort(tgt, resp_id=pre[0].get("respId"), verify=False)
                    time.sleep(0.4)
            except Exception:
                pass
            del_res = backend_delete_conversation(acct, cid)

        with state_lock():
            entries = load_sessions_raw()
            found = False
            for e in entries:
                if int(e["acct"]) == acct and (e["name"] == name or (cid and e.get("convId") == cid)):
                    e["convId"] = None
                    e["project"] = None
                    found = True
                    break
            if not found:
                entries.append({"name": name, "acct": acct, "convId": None, "project": None})
            save_sessions_raw(entries)

            if cid:
                st = load_state()
                key = f"{acct}:{cid}"
                st.get("convs", {}).pop(key, None)
                st.get("acked", {}).pop(key, None)
                save_state(st)

                # Also scrub from legacy ROSTER_FILE so deleted sessions never ghost back
                if ROSTER_FILE.exists():
                    try:
                        roster = json.loads(ROSTER_FILE.read_text())
                        tabs = roster.get("tabs")
                        if isinstance(tabs, list):
                            new_tabs = [t for t in tabs if cid not in str(t.get("url") or "")]
                            if len(new_tabs) != len(tabs):
                                roster["tabs"] = new_tabs
                                ROSTER_FILE.write_text(json.dumps(roster, indent=2) + "\n")
                    except Exception:
                        pass

        # Immediately strip project name & flip slot to FREE in live Fleet Control Panel
        try:
            ab_eval(
                f"""(() => {{
                  const msg = {{ type: 'WORKER_RELEASED', acct: {acct}, name: {json.dumps(name)}, oldConvId: {json.dumps(cid)} }};
                  try {{ window.__ZED_FLEET_PANEL__?.releaseWorker?.({acct}, {json.dumps(name)}, {json.dumps(cid)}); }} catch (_) {{}}
                  try {{ const c = new BroadcastChannel('zed_fleet_sync_v1'); c.postMessage(msg); c.close(); }} catch (_) {{}}
                  return true;
                }})()""",
                timeout=10,
                retries=0,
            )
        except Exception:
            pass
        results.append({
            "name": name,
            "acct": acct,
            "oldConvId": cid,
            "ok": True,
            "aborted": abort_res,
            "deleted": del_res,
        })
    return results


def tag_project_sessions(
    project: str,
    *,
    targets: list[str] | None = None,
    all_untagged: bool = False,
    active_only: bool = True,
) -> dict:
    """Assign `project` to specified or currently untagged active worker slots atomically."""
    proj = sanitize_project_name(project)
    assert proj is not None
    want_set = set(targets or [])
    tagged: list[str] = []
    with state_lock():
        entries = load_sessions_raw()
        st = load_state()
        convs = st.setdefault("convs", {})
        for e in entries:
            cid = e.get("convId")
            if not cid:
                continue
            key = f"{e['acct']}:{cid}"
            c = convs.get(key, {})
            if want_set and e["name"] not in want_set and cid not in want_set:
                continue
            if all_untagged and e.get("project"):
                continue
            if active_only and not want_set:
                if c.get("kind") in ("DONE_ACKED", "DONE_WAIT", "IDLE", "FREE"):
                    continue
            e["project"] = proj
            if key in convs:
                convs[key]["project"] = proj
            tagged.append(e["name"])
        save_sessions_raw(entries)
        save_state(st)
    return {"ok": True, "project": proj, "taggedCount": len(tagged), "tagged": tagged}


def backend_list_convs(acct: int, limit: int = 20) -> dict:
    js = f"""(async () => {{
{ACCOUNT_CTX_HELPER_JS}
  const r = await batchRpc({acct}, 'MaZiqc', [{int(limit)}, null, [0, null, 1]], `/u/{acct}/app`);
  const list = Array.isArray(r.parsed?.[2]) ? r.parsed[2] : [];
  const convs = list.map(c => ({{
    convId: String(c?.[0] || '').replace(/^c_/, ''),
    title: c?.[1] || '',
    tsSec: Array.isArray(c?.[5]) ? c[5][0] : null,
    lastCand: c?.[21] || null,
  }}));
  return JSON.stringify({{ ok: r.status === 200, status: r.status, acct: {acct}, count: convs.length, convs }});
}})()"""
    res = ab_eval(js, timeout=30)
    return res if isinstance(res, dict) else {"ok": False, "raw": res}


def backend_quota(accts: list[int]) -> list[dict]:
    js = f"""(async () => {{
  const accts = {json.dumps(accts)};
  const DEFAULT_QSIG = "2/yV6ogJH305BmDAuEcd/qMMe5cm2NO9iZW2ahPv/ynt0=";
  const vars = JSON.stringify({{ includeUsageLimits: true, g1Request: {{}}, workspaceRequest: {{}} }});
  let qsig = (() => {{
    try {{ return sessionStorage.getItem('__zedUsageQsig_v1') || DEFAULT_QSIG; }} catch (_) {{ return DEFAULT_QSIG; }}
  }})();
  async function discoverLiveUsageQsig() {{
    try {{
      const scripts = [...document.querySelectorAll('script[src]')].map(s => s.src).filter(u => /gstatic\\.com|boq-bard-web|gemini\\.google\\.com/.test(u));
      const htmlResp = await fetch('/u/0/app', {{ credentials: 'include', redirect: 'manual', signal: AbortSignal.timeout(12000) }});
      if (htmlResp.ok) {{
        const h = await htmlResp.text();
        for (const m of h.matchAll(/https:\\/\\/www\\.gstatic\\.com\\/[^"'\\s<>]+\\.js/g)) scripts.push(m[0]);
      }}
      const uniq = [...new Set(scripts)].slice(0, 24);
      for (const src of uniq) {{
        try {{
          const r = await fetch(src, {{ signal: AbortSignal.timeout(10000) }});
          if (!r.ok) continue;
          const body = await r.text();
          const idx = body.indexOf('includeUsageLimits');
          if (idx < 0) continue;
          const win = body.slice(Math.max(0, idx - 600), Math.min(body.length, idx + 600));
          const m = win.match(/["']([A-Za-z0-9+/]{{32,64}}={{0,2}})["']/);
          if (m && m[1]) {{
            try {{ sessionStorage.setItem('__zedUsageQsig_v1', m[1]); }} catch (_) {{}}
            return m[1];
          }}
        }} catch (_) {{}}
      }}
    }} catch (_) {{}}
    return null;
  }}
  let refreshedQsig = false;
  const out = [];
  for (const a of accts) {{
    try {{
      const runOnce = async (sig) => {{
        const qs = new URLSearchParams({{ query_signature: sig, variables: vars }});
        return await fetch(`/u/${{a}}/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery?${{qs}}`, {{
          method: 'GET',
          credentials: 'same-origin',
          redirect: 'manual',
          headers: {{ Accept: 'application/json' }},
          signal: AbortSignal.timeout(12000),
        }});
      }};
      let r = await runOnce(qsig);
      if (r.type === 'opaqueredirect' || r.status === 429) {{
        out.push({{ acct: a, blocked: r.type === 'opaqueredirect' ? 'SORRY_REDIRECT' : 'HTTP_429', status: r.status }});
        break;
      }}
      let txt = await r.text();
      let firstObj = null;
      const parseFirst = (s) => {{
        try {{
          const parsed = JSON.parse(s);
          return Array.isArray(parsed) ? parsed[0] : parsed;
        }} catch (_) {{
          const m = s.match(/\\{{\\s*"data"[\\s\\S]*?"path":\\s*\\[\\]\\s*\\}}/);
          if (m) try {{ return JSON.parse(m[0]); }} catch (__) {{}}
          return null;
        }}
      }};
      firstObj = parseFirst(txt);
      if ((!r.ok || !firstObj?.data?.viewer) && !refreshedQsig) {{
        refreshedQsig = true;
        const found = await discoverLiveUsageQsig();
        if (found && found !== qsig) {{
          qsig = found;
          r = await runOnce(qsig);
          txt = await r.text();
          firstObj = parseFirst(txt);
        }}
      }}
      const viewer = firstObj?.data?.viewer || null;
      const usage = viewer?.if_can_see_usage_limits?.rpcs?.getUsageInfo || null;
      const attrs = viewer?.status?.accountAttributes || null;
      out.push({{
        acct: a,
        status: r.status,
        subscriptionTier: usage?.subscriptionTier || null,
        isDasherAccount: !!attrs?.isDasherAccount,
        pools: usage?.pools || null,
      }});
    }} catch (e) {{
      out.push({{ acct: a, err: String(e) }});
    }}
    await new Promise(res => setTimeout(res, 400));
  }}
  return JSON.stringify(out);
}})()"""
    res = ab_eval(js, timeout=45)
    return res if isinstance(res, list) else [{"raw": res}]


def backend_audit_effort(items: list[dict] | None = None) -> list[dict]:
    """Audit server-recorded `modelAttributionName`, `resolvedModeCategory`, and `thinkingLevel`
    for all tracked conversations via `SavedConversationPageQuery` (zero tab switches)."""
    if items is None:
        items = load_tracked_conversations()
    if not items:
        return []
    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    lite = [{"name": it["name"], "acct": int(it["acct"]), "convId": it["convId"]} for it in items]
    js = f"""(async () => {{
{GQL_HELPER_JS}
  const items = {json.dumps(lite)};
  const byAcct = {{}};
  for (const it of items) (byAcct[it.acct] ||= []).push(it);
  const results = [];
  await Promise.all(Object.entries(byAcct).map(async ([acctStr, list]) => {{
    const acct = Number(acctStr);
    for (const it of list) {{
      try {{
        const res = await gqlExecuteQuery(acct, 'SavedConversationPageQuery', {{ conversationId: 'c_' + it.convId }});
        const t0 = res?.body?.data?.viewer?.conversationTurns?.edges?.[0]?.node;
        const r = t0?.response || {{}};
        results.push({{
          name: it.name,
          acct,
          convId: it.convId,
          reqId: t0?.currentTurnIdentifiers?.requestId || null,
          modelAttr: r.modelAttributionName || null,
          modeCategory: r.resolvedModeCategory || null,
          thinkingLevel: r.thinkingLevel || null,
          finalResponse: r.finalResponse,
          failed: r.responseFailed,
        }});
      }} catch (e) {{
        results.push({{ name: it.name, acct, convId: it.convId, err: String(e) }});
      }}
      await new Promise(r => setTimeout(r, 150));
    }}
  }}));
  return JSON.stringify(results);
}})()"""
    res = ab_eval(js, timeout=60)
    return res if isinstance(res, list) else [{"raw": res}]


def backend_new_worker(
    acct: int,
    prompt: str,
    name: str | None = None,
    model: str | None = DEFAULT_MODEL,
    effort: str | None = DEFAULT_EFFORT,
    register: bool = True,
    force: bool = False,
    project: str | None = None,
) -> dict:
    """Create a brand-new Task (`FEATURE_MODE_REMY`) worker directly via GraphQL `executeSubscription`
    with zero tab opens, zero DOM clicks, `# Project: <proj>` first-line tagging, and verified `4 Neon High` effort."""
    proj = sanitize_project_name(project) or extract_project_from_text(prompt)
    prompt = ensure_project_header(prompt, proj)

    with state_lock():
        existing_entries = load_sessions_raw()
        active_on_acct = [s for s in existing_entries if int(s["acct"]) == int(acct) and s.get("convId")]
        if not force and len(active_on_acct) >= MAX_WORKERS_PER_ACCOUNT:
            raise RuntimeError(
                f"PER_ACCOUNT_WORKER_LIMIT: u/{acct} already has {len(active_on_acct)} active workers "
                f"(hard server limit: {MAX_WORKERS_PER_ACCOUNT} concurrent tasks per account; pass --force to override)."
            )
        # If no explicit name was given, reuse an unnamed free slot on this account when one exists
        reserved_slot_name = name
        if not reserved_slot_name:
            free_on_acct = [s for s in existing_entries if int(s["acct"]) == int(acct) and not s.get("convId") and not s.get("project")]
            if free_on_acct:
                reserved_slot_name = free_on_acct[0]["name"]

    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    js = f"""(async () => {{
{GQL_HELPER_JS}
  const send = await gqlSendTaskTurn({{
    acct: {int(acct)},
    convId: null,
    text: {json.dumps(prompt)},
    model: {json.dumps(model or DEFAULT_MODEL)},
    effort: {json.dumps(effort or DEFAULT_EFFORT)},
    isConfirmation: false,
  }});
  let verify = null;
  if (send.ok && send.convId) {{
    await new Promise(r => setTimeout(r, 2500));
    const q = await gqlExecuteQuery({int(acct)}, 'SavedConversationPageQuery', {{ conversationId: 'c_' + send.convId }});
    const t0 = q?.body?.data?.viewer?.conversationTurns?.edges?.[0]?.node;
    const r = t0?.response || {{}};
    verify = {{
      reqId: t0?.currentTurnIdentifiers?.requestId || null,
      modelAttr: r.modelAttributionName || null,
      modeCategory: r.resolvedModeCategory || null,
      thinkingLevel: r.thinkingLevel || null,
      finalResponse: r.finalResponse,
    }};
  }}
  return JSON.stringify({{ send, verify }});
}})()"""
    res = ab_eval(js, timeout=60, retries=0)
    if not isinstance(res, dict):
        return {"ok": False, "raw": res}
    send = res.get("send") or {}
    verify = res.get("verify") or {}
    cid = send.get("convId")
    ok = bool(send.get("ok") and cid)
    worker_name = reserved_slot_name or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_new")
    if ok and register and cid:
        with state_lock():
            entries = load_sessions_raw()
            replaced = False
            for e in entries:
                if int(e["acct"]) == int(acct) and e["name"] == worker_name:
                    e["convId"] = str(cid)
                    e["project"] = proj
                    replaced = True
                    break
            if not replaced:
                entries.append({"name": worker_name, "acct": int(acct), "convId": str(cid), "project": proj})
            save_sessions_raw(entries)
            st = load_state()
            now_ts = int(time.time())
            st.setdefault("convs", {})[f"{int(acct)}:{cid}"] = {
                "name": worker_name,
                "acct": int(acct),
                "convId": str(cid),
                "project": proj,
                "respId": verify.get("reqId") or send.get("reqId"),
                "candState": [1],
                "stepCount": 0,
                "lastStep": "Starting turn…",
                "lastChangeTs": now_ts,
                "firstSeenTs": now_ts,
                "lastPollTs": now_ts,
                "errStreak": 0,
                "kind": "LIVE",
            }
            save_state(st)
        broadcast_panel_sync({
            "type": "PROMPT_STARTED",
            "acct": int(acct),
            "convId": str(cid),
            "respId": verify.get("reqId") or send.get("reqId"),
            "name": worker_name,
            "project": proj,
        })
    return {
        "ok": ok,
        "name": worker_name,
        "acct": int(acct),
        "convId": cid,
        "project": proj,
        "send": send,
        "verify": verify,
        "effortVerified": verify.get("thinkingLevel") == send.get("requestedThinkingLevel"),
    }


def backend_prompt_batch(
    jobs: list[tuple[dict, str]] | list[tuple[dict, str, str | None, str | None]],
    stagger_s: float = 2.0,
    return_home: bool = True,
    model: str | None = DEFAULT_MODEL,
    effort: str | None = DEFAULT_EFFORT,
    project: str | None = None,
    force: bool = False,
    skip_pre_scan: bool = False,
    verify_delay_ms: int = 2500,
) -> list[dict]:
    """Submit prompts/resumes to one or more conversations across ANY accounts via 100% direct GraphQL
    `executeSubscription` + `x-goog-ext-525001261-bin` Protobuf routing header.

    - Enforces exclusive project ownership: refuses to touch workers owned by another project!
    - If a target is an unnamed FREE slot (`convId=None`), atomically claims it for `project`,
      prepends `# Project: <project>` as line 1, starts a brand-new Gemini session, and binds it.
    """
    _ = return_home
    if not jobs:
        return []
    proj = sanitize_project_name(project)
    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    # Interleave jobs round-robin across accounts so requests spread evenly across logins
    by_acct: dict[int, list[tuple[dict, str, str | None, str | None]]] = {}
    for item in jobs:
        if len(item) == 4:
            tgt, txt, j_model, j_effort = item
        else:
            tgt, txt = item
            j_model, j_effort = model, effort
        by_acct.setdefault(int(tgt["acct"]), []).append((tgt, txt, j_model, j_effort))
    ordered: list[tuple[dict, str, str | None, str | None]] = []
    accts = sorted(by_acct.keys())
    idx = 0
    while True:
        added = False
        for a in accts:
            if idx < len(by_acct[a]):
                ordered.append(by_acct[a][idx])
                added = True
        if not added:
            break
        idx += 1

    last_acct_ts: dict[int, float] = {}
    rate_limited_accts: set[int] = set()
    results: list[dict] = []
    for i, (tgt, text, j_model, j_effort) in enumerate(ordered):
        acct = int(tgt["acct"])
        name = str(tgt["name"])
        if acct in rate_limited_accts:
            results.append({
                "name": name,
                "acct": acct,
                "convId": tgt.get("convId"),
                "ok": False,
                "skipped_1095": True,
                "error": "skipped_after_acct_1095",
            })
            continue
        eff_proj = proj or extract_project_from_text(text) or sanitize_project_name(tgt.get("project"))

        # Re-read live slot ownership under lock to prevent cross-agy claim races!
        starting_fresh = False
        old_unnamed_cid = None
        cid = tgt.get("convId")
        try:
            with state_lock():
                entries = load_sessions_raw()
                slot = next((e for e in entries if int(e["acct"]) == acct and e["name"] == name), None)
                if slot is not None:
                    cur_owner = sanitize_project_name(slot.get("project"))
                    cur_cid = slot.get("convId")
                    if eff_proj and cur_owner and cur_owner != eff_proj and not force:
                        raise RuntimeError(
                            f"PROJECT_OWNERSHIP_CONFLICT: worker {name} belongs to project '{cur_owner}', refused for '{eff_proj}'"
                        )
                    cid = cur_cid
                    if not cur_cid:
                        # Claim unnamed free slot atomically before RPC
                        starting_fresh = True
                        if eff_proj:
                            slot["project"] = eff_proj
                            save_sessions_raw(entries)
                    elif eff_proj and not cur_owner:
                        # Claiming an unnamed legacy idle session -> start fresh session after deleting old one
                        starting_fresh = True
                        old_unnamed_cid = cur_cid
                        slot["convId"] = None
                        slot["project"] = eff_proj
                        save_sessions_raw(entries)
                else:
                    assert_project_ownership(tgt, eff_proj, allow_claim_unnamed=True, force=force)
                    if not cid:
                        starting_fresh = True
        except Exception as exc:
            results.append({"name": name, "acct": acct, "convId": cid, "ok": False, "error": str(exc)})
            continue

        prev_ts = last_acct_ts.get(acct, 0.0)
        wait_acct = max(1.2, stagger_s) - (time.time() - prev_ts)
        if prev_ts > 0 and wait_acct > 0:
            time.sleep(wait_acct)

        if old_unnamed_cid:
            try:
                backend_delete_conversation(acct, old_unnamed_cid)
            except Exception:
                pass

        old_resp_id = tgt.get("respId")
        if not starting_fresh and cid and not skip_pre_scan:
            pre_scan = backend_scan([{"name": name, "acct": acct, "convId": cid, "project": eff_proj}], spacing_ms=50)
            pre_rec = pre_scan[0] if pre_scan else {}
            old_resp_id = pre_rec.get("respId")
            if pre_rec.get("candState") == [1]:
                results.append({"name": name, "acct": acct, "convId": cid, "ok": False, "error": "already_running_on_backend", "respId": old_resp_id})
                continue

        send_text = ensure_project_header(text, eff_proj) if starting_fresh else text
        send_cid = None if starting_fresh else cid
        use_model = j_model or model or DEFAULT_MODEL
        use_effort = j_effort or effort or DEFAULT_EFFORT
        js = f"""(async () => {{
{GQL_HELPER_JS}
  const send = await gqlSendTaskTurn({{
    acct: {acct},
    convId: {json.dumps(send_cid)},
    text: {json.dumps(send_text)},
    model: {json.dumps(use_model)},
    effort: {json.dumps(use_effort)},
    isConfirmation: false,
  }});
  let verify = null;
  const targetCid = send.convId || {json.dumps(send_cid)};
  if (send.ok && targetCid) {{
    await new Promise(r => setTimeout(r, {int(verify_delay_ms)}));
    try {{
      const q = await gqlExecuteQuery({acct}, 'SavedConversationPageQuery', {{ conversationId: 'c_' + targetCid }});
      const t0 = q?.body?.data?.viewer?.conversationTurns?.edges?.[0]?.node;
      const r = t0?.response || {{}};
      verify = {{
        reqId: t0?.currentTurnIdentifiers?.requestId || null,
        modelAttr: r.modelAttributionName || null,
        modeCategory: r.resolvedModeCategory || null,
        thinkingLevel: r.thinkingLevel || null,
        finalResponse: r.finalResponse,
        failed: r.responseFailed,
      }};
    }} catch (e) {{
      verify = {{ err: String(e) }};
    }}
  }}
  return JSON.stringify({{ send, verify }});
}})()"""
        try:
            res = ab_eval(js, timeout=45, retries=0)
        except Exception as exc:
            if starting_fresh:
                with state_lock():
                    entries = load_sessions_raw()
                    for e in entries:
                        if int(e["acct"]) == acct and e["name"] == name and not e.get("convId"):
                            e["project"] = None
                    save_sessions_raw(entries)
            results.append({"name": name, "acct": acct, "convId": send_cid, "ok": False, "error": str(exc)})
            continue
        last_acct_ts[acct] = time.time()
        send = res.get("send") if isinstance(res, dict) else {}
        verify = res.get("verify") if isinstance(res, dict) else {}
        if isinstance(send, dict) and send.get("blocked"):
            if starting_fresh:
                with state_lock():
                    entries = load_sessions_raw()
                    for e in entries:
                        if int(e["acct"]) == acct and e["name"] == name and not e.get("convId"):
                            e["project"] = None
                    save_sessions_raw(entries)
            results.append({"name": name, "acct": acct, "convId": send_cid, "ok": False, "blocked": send})
            break
        final_cid = (send or {}).get("convId") or send_cid
        new_req_id = (verify or {}).get("reqId") or (send or {}).get("reqId")
        ok = bool(
            isinstance(send, dict)
            and send.get("ok")
            and final_cid
            and (starting_fresh or new_req_id != old_resp_id or (verify or {}).get("finalResponse") is False)
        )
        effort_ok = bool(verify and verify.get("thinkingLevel") == (send or {}).get("requestedThinkingLevel"))
        if ok:
            with state_lock():
                entries = load_sessions_raw()
                updated = False
                for e in entries:
                    if int(e["acct"]) == acct and e["name"] == name:
                        e["convId"] = str(final_cid)
                        if eff_proj:
                            e["project"] = eff_proj
                        updated = True
                        break
                if not updated:
                    entries.append({"name": name, "acct": acct, "convId": str(final_cid), "project": eff_proj})
                save_sessions_raw(entries)
                st = load_state()
                now_ts = int(time.time())
                if old_unnamed_cid:
                    st.get("convs", {}).pop(f"{acct}:{old_unnamed_cid}", None)
                    st.get("acked", {}).pop(f"{acct}:{old_unnamed_cid}", None)
                st.setdefault("convs", {})[f"{acct}:{final_cid}"] = {
                    "name": name,
                    "acct": acct,
                    "convId": str(final_cid),
                    "project": eff_proj,
                    "respId": new_req_id,
                    "candState": [1],
                    "stepCount": 0,
                    "lastStep": "Starting turn…",
                    "lastChangeTs": now_ts,
                    "firstSeenTs": now_ts,
                    "lastPollTs": now_ts,
                    "errStreak": 0,
                    "kind": "LIVE",
                }
                save_state(st)
            broadcast_panel_sync({
                "type": "PROMPT_STARTED",
                "acct": acct,
                "convId": str(final_cid),
                "oldConvId": old_unnamed_cid,
                "respId": new_req_id,
                "name": name,
                "project": eff_proj,
                "modelAttr": (verify or {}).get("modelAttr"),
                "thinkingLevel": (verify or {}).get("thinkingLevel"),
            })
        elif starting_fresh:
            with state_lock():
                entries = load_sessions_raw()
                for e in entries:
                    if int(e["acct"]) == acct and e["name"] == name and not e.get("convId"):
                        e["project"] = None
                save_sessions_raw(entries)
        if not ok and "1095" in str((send or {}).get("errSnippet") or ""):
            rate_limited_accts.add(acct)
        results.append({
            "name": name,
            "acct": acct,
            "convId": final_cid,
            "project": eff_proj,
            "startedFresh": starting_fresh,
            "ok": ok,
            "effortVerified": effort_ok,
            "oldRespId": old_resp_id,
            "send": send,
            "verify": verify,
        })
        if i + 1 < len(ordered) and stagger_s > 0:
            next_acct = int(ordered[i + 1][0]["acct"])
            if next_acct == acct:
                time.sleep(stagger_s)
            elif stagger_s > 0.2:
                time.sleep(min(0.25, stagger_s))
    return results


def backend_claim_and_start(
    project: str,
    requests: list[dict],
    *,
    stagger_s: float = 1.5,
    model: str | None = DEFAULT_MODEL,
    effort: str | None = DEFAULT_EFFORT,
    max_active_per_acct: int = 15,
) -> list[dict]:
    """Atomically claim unnamed FREE worker slots for `project`, prepend `# Project: <project>`,
    start fresh Gemini sessions, and bind them exclusively to `project`."""
    proj = sanitize_project_name(project)
    if not proj:
        raise ValueError("claim requires a non-empty --project name")
    jobs: list[tuple[dict, str, str | None, str | None]] = []
    unfilled: list[dict] = []

    with state_lock():
        entries = load_sessions_raw()
        st = load_state()
        convs = st.get("convs", {})
        active_cnt: dict[int, int] = {}
        for e in entries:
            if e.get("convId"):
                a = int(e["acct"])
                active_cnt[a] = active_cnt.get(a, 0) + 1

        used_slots: set[tuple[int, str]] = set()

        def pick_free(want_acct: int | None, want_name: str | None) -> dict | None:
            cands = []
            for e in entries:
                key = (int(e["acct"]), str(e["name"]))
                if key in used_slots:
                    continue
                if e.get("project"):
                    continue  # Strictly NEVER claim a worker owned by another project!
                if want_name and e["name"] != want_name:
                    continue
                if want_acct is not None and int(e["acct"]) != int(want_acct):
                    continue
                cid = e.get("convId")
                if cid:
                    c = convs.get(f"{e['acct']}:{cid}", {})
                    if c.get("kind") not in (None, "", "DONE_ACKED", "DONE_WAIT", "IDLE", "FREE"):
                        continue
                else:
                    if active_cnt.get(int(e["acct"]), 0) >= max_active_per_acct:
                        continue
                # Prefer clean convId=None slots first, then accounts with fewest active workers
                cands.append((0 if not cid else 1, active_cnt.get(int(e["acct"]), 0), int(e["acct"]), str(e["name"]), e))
            if not cands:
                return None
            cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
            chosen = cands[0][4]
            used_slots.add((int(chosen["acct"]), str(chosen["name"])))
            if not chosen.get("convId"):
                active_cnt[int(chosen["acct"])] = active_cnt.get(int(chosen["acct"]), 0) + 1
            return dict(chosen)

        for idx, req in enumerate(requests):
            want_acct = int(req["acct"]) if req.get("acct") is not None else None
            want_name = str(req["name"]) if req.get("name") else None
            if req.get("file"):
                txt = pathlib.Path(req["file"]).read_text()
            else:
                txt = str(req.get("text") or "")
            if not txt.strip():
                unfilled.append({"index": idx, "ok": False, "error": "empty_prompt"})
                continue
            slot = pick_free(want_acct, want_name)
            if slot is None:
                unfilled.append({"index": idx, "ok": False, "error": "no_unnamed_free_worker_available", "acct": want_acct, "name": want_name})
                continue
            jobs.append((slot, txt, req.get("model", model), req.get("effort", effort)))

    started = backend_prompt_batch(
        jobs,
        stagger_s=stagger_s,
        return_home=True,
        model=model,
        effort=effort,
        project=proj,
    ) if jobs else []
    return started + unfilled


def backend_approve_batch(
    targets: list[dict],
    stagger_s: float = 2.0,
    return_home: bool = True,
    model: str | None = DEFAULT_MODEL,
    effort: str | None = DEFAULT_EFFORT,
) -> list[dict]:
    """Programmatically approve Computer Use `remyConfirmationCard` prompts via 100% direct GraphQL API
    (zero tabs, zero DOM clicks, zero focus steal) while refusing Google Drive/Workspace connect dialogs."""
    _ = return_home
    if not targets:
        return []
    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    by_acct: dict[int, list[dict]] = {}
    for tgt in targets:
        by_acct.setdefault(int(tgt["acct"]), []).append(tgt)
    ordered: list[dict] = []
    accts_sorted = sorted(by_acct.keys())
    idx = 0
    while True:
        added = False
        for a in accts_sorted:
            if idx < len(by_acct[a]):
                ordered.append(by_acct[a][idx])
                added = True
        if not added:
            break
        idx += 1

    last_acct_ts: dict[int, float] = {}
    results: list[dict] = []
    use_model = model or DEFAULT_MODEL
    use_effort = effort or DEFAULT_EFFORT
    for i, tgt in enumerate(ordered):
        acct = int(tgt["acct"])
        cid = tgt["convId"]
        prev_ts = last_acct_ts.get(acct, 0.0)
        wait_acct = 2.0 - (time.time() - prev_ts)
        if prev_ts > 0 and wait_acct > 0:
            time.sleep(wait_acct)

        pre_scan = backend_scan([tgt], spacing_ms=50)
        pre_rec = pre_scan[0] if pre_scan else {}
        old_resp_id = pre_rec.get("respId")
        if pre_rec.get("candState") == [1]:
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": True, "alreadyRunning": True, "respId": old_resp_id})
            continue

        js = f"""(async () => {{
{GQL_HELPER_JS}
  const acct = {acct};
  const cid = {json.dumps(cid)};
  // 1. Inspect latest turn via SavedConversationPageQuery to verify card safety and extract exact action userQuery
  const q0 = await gqlExecuteQuery(acct, 'SavedConversationPageQuery', {{ conversationId: 'c_' + cid }});
  const t0 = q0?.body?.data?.viewer?.conversationTurns?.edges?.[0]?.node || null;
  let card = null;
  function findCard(o) {{
    if (!o || typeof o !== 'object' || card) return;
    if (o.remyConfirmationCard && (o.remyConfirmationCard.headerText || o.remyConfirmationCard.groupedPrimaryActions)) {{
      card = o.remyConfirmationCard;
      return;
    }}
    if (Array.isArray(o)) {{ for (const v of o) findCard(v); return; }}
    for (const v of Object.values(o)) findCard(v);
  }}
  findCard(t0?.response);
  const HANDOFF_RE = /hand\\s+off\\s+tasks\\s+to\\s+gemini/i;
  const DENY_RE = /connect these google apps|google workspace|google drive|gmail|google calendar|google keep|google tasks|youtube/i;
  const cardTxt = card ? `${{card.headerText || ''}} ${{card.bodyText || ''}}` : '';
  let actionQuery = 'Allow';
  if (card && HANDOFF_RE.test(cardTxt)) {{
    const allBtns = [
      ...(card?.groupedSecondaryActions || []),
      ...(card?.secondaryButtons || []),
      ...(card?.groupedPrimaryActions || []),
      ...(card?.primaryButtons || []),
    ];
    const noBtn = allBtns.find(a => /no\\s+thank\\s*you|no\\s+thanks|not\\s+now|dismiss/i.test(String(a?.labelText || '')));
    actionQuery = noBtn?.action?.userQuery
      ? String(noBtn.action.userQuery)
      : 'No thank you — decline personal assistant handoff and continue my task.';
  }} else if (card && DENY_RE.test(cardTxt)) {{
    return JSON.stringify({{ ok: false, refused: 'google_connector_dialog', cardHeader: card.headerText || '', cardBody: (card.bodyText || '').slice(0, 160) }});
  }} else {{
    const primaryList = [...(card?.groupedPrimaryActions || []), ...(card?.primaryButtons || [])];
    const allowBtn = primaryList.find(a => /allow|confirm|proceed|approve|run/i.test(String(a?.labelText || ''))) || primaryList[0];
    if (allowBtn?.action?.userQuery) actionQuery = String(allowBtn.action.userQuery);
  }}
  const send = await gqlSendTaskTurn({{
    acct,
    convId: cid,
    text: actionQuery,
    model: {json.dumps(use_model)},
    effort: {json.dumps(use_effort)},
    isConfirmation: true,
  }});
  let verify = null;
  if (send.ok) {{
    await new Promise(r => setTimeout(r, 1500));
    try {{
      const q1 = await gqlExecuteQuery(acct, 'SavedConversationPageQuery', {{ conversationId: 'c_' + cid }});
      const n1 = q1?.body?.data?.viewer?.conversationTurns?.edges?.[0]?.node;
      const r1 = n1?.response || {{}};
      verify = {{
        reqId: n1?.currentTurnIdentifiers?.requestId || null,
        modelAttr: r1.modelAttributionName || null,
        modeCategory: r1.resolvedModeCategory || null,
        thinkingLevel: r1.thinkingLevel || null,
        finalResponse: r1.finalResponse,
        failed: r1.responseFailed,
      }};
    }} catch (e) {{
      verify = {{ err: String(e) }};
    }}
  }}
  return JSON.stringify({{
    ok: !!send.ok,
    actionQuery,
    cardHeader: card?.headerText || null,
    send,
    verify,
  }});
}})()"""
        try:
            res = ab_eval(js, timeout=30, retries=0)
        except Exception as exc:
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": False, "error": str(exc)})
            continue
        last_acct_ts[acct] = time.time()
        if not isinstance(res, dict):
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": False, "raw": res})
            continue
        if res.get("refused"):
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, **res})
            continue
        send = res.get("send") or {}
        verify = res.get("verify") or {}
        if send.get("blocked"):
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": False, "blocked": send})
            break
        new_req_id = verify.get("reqId") or send.get("reqId")
        ok = bool(send.get("ok") and (new_req_id != old_resp_id or verify.get("finalResponse") is False))
        if ok:
            broadcast_panel_sync({
                "type": "PROMPT_STARTED",
                "acct": acct,
                "convId": cid,
                "respId": new_req_id,
                "name": tgt["name"],
                "project": tgt.get("project"),
                "modelAttr": verify.get("modelAttr"),
                "thinkingLevel": verify.get("thinkingLevel"),
            })
        results.append({
            "name": tgt["name"],
            "acct": acct,
            "convId": cid,
            "ok": ok,
            "effortVerified": verify.get("thinkingLevel") == send.get("requestedThinkingLevel"),
            "actionQuery": res.get("actionQuery"),
            "cardHeader": res.get("cardHeader"),
            "send": send,
            "verify": verify,
        })
        if i + 1 < len(ordered):
            time.sleep(max(1.0, stagger_s))
    return results

def ensure_u0_hub_alive() -> None:
    """Deprecated legacy bus hook: direct batchexecute RPCs only require WIZ_global_data (checked by check_hub_and_sorry_gate).
    Never invoke legacy gemini_bus.py upgrade-hub here because it overwrites gemini_bus_roster.json with open tabs."""
    return


def push_state_to_panel(
    rows: list[dict],
    *,
    force_target: bool = False,
    replace: bool = False,
    project: str | None = None,
) -> dict:
    """Push authoritative live backend worker state directly into the Fleet Control Panel tab.

    NEVER degrades known worker status to `UNKNOWN`: every row is hydrated from persisted
    `STATE_FILE["convs"]` and `SESSIONS_FILE` (including `project` and `FREE` slots), and
    per-project watchers NEVER send `replace=True` (so sibling projects' cards remain intact).
    """
    if not rows:
        return {"ok": True, "pushed": 0}
    proj_filter = sanitize_project_name(project)
    eff_replace = bool(replace and proj_filter is None)
    st = load_state()
    acked = st.get("acked", {})
    convs = st.get("convs", {})
    reg_by_name = {(int(e["acct"]), str(e["name"])): e for e in load_sessions_raw()}
    payload = []
    for r in rows:
        acct = int(r["acct"])
        name = str(r["name"])
        cid = r.get("convId")
        reg = reg_by_name.get((acct, name))
        if not cid:
            payload.append(
                {
                    "acct": acct,
                    "convId": None,
                    "name": name,
                    "project": None,
                    "kind": "FREE",
                    "candState": None,
                    "respId": None,
                    "stepCount": 0,
                    "lastStep": "",
                    "respTail": "",
                    "dlUrls": [],
                    "zipNames": [],
                    "lastChangeTs": r.get("lastChangeTs"),
                    "ackedRespId": None,
                }
            )
            continue
        key = f"{acct}:{cid}"
        persisted = convs.get(key, {})
        ack_entry = acked.get(key)
        ack_rid = ack_entry.get("respId") if isinstance(ack_entry, dict) else (ack_entry if isinstance(ack_entry, str) else None)
        raw_kind = r.get("kind") or persisted.get("kind") or ""
        kind = str(raw_kind) if raw_kind else "UNKNOWN"
        row_proj = sanitize_project_name(
            r.get("project")
            or (reg.get("project") if reg else None)
            or persisted.get("project")
        )
        payload.append(
            {
                "acct": acct,
                "convId": str(cid),
                "name": name,
                "project": row_proj,
                "kind": kind,
                "candState": r.get("candState") if r.get("candState") is not None else persisted.get("candState"),
                "respId": r.get("respId") or persisted.get("respId"),
                "stepCount": int(r["stepCount"]) if "stepCount" in r and r["stepCount"] is not None else int(persisted.get("stepCount") or 0),
                "lastStep": str(r.get("lastStep") if r.get("lastStep") else persisted.get("lastStep") or "")[:120],
                "respTail": str(r.get("respTail") or "")[:240],
                "dlUrls": list(r.get("dlUrls") or []),
                "zipNames": list(r.get("zipNames") or [])[:6],
                "lastChangeTs": r.get("lastChangeTs") or persisted.get("lastChangeTs"),
                "ackedRespId": ack_rid,
            }
        )
    js = f"""(() => {{
      const sessions = {json.dumps(payload)};
      const opts = {{ forceTarget: {json.dumps(force_target)}, replace: {json.dumps(eff_replace)}, liveUpdate: true }};
      let direct = null;
      try {{
        if (window.__ZED_FLEET_PANEL__?.seedSessions) {{
          direct = window.__ZED_FLEET_PANEL__.seedSessions(sessions, opts);
        }}
      }} catch (e) {{ direct = {{ err: String(e) }}; }}
      try {{
        const ch = new BroadcastChannel('zed_fleet_sync_v1');
        ch.postMessage({{ type: 'SYNC_STATE', sessions, forceTarget: opts.forceTarget, replace: opts.replace, liveUpdate: true }});
        ch.close();
      }} catch (_) {{}}
      return JSON.stringify({{ ok: true, pushed: sessions.length, direct }});
    }})()"""
    try:
        res = ab_eval(js, timeout=20, retries=1)
        return res if isinstance(res, dict) else {"ok": True, "pushed": len(payload)}
    except Exception as exc:
        return {"ok": False, "err": str(exc)}


def push_hydrated_state_to_panel(
    *,
    project: str | None = None,
    include_free: bool = True,
    force_target: bool = False,
    replace: bool = False,
) -> dict:
    """Push fully hydrated disk state (never bare `kind=UNKNOWN` shells) to the Fleet Control Panel."""
    items = load_tracked_conversations(project=project, include_free=include_free)
    return push_state_to_panel(items, force_target=force_target, replace=replace, project=project)


def drain_dispatch_queue(
    dispatch_dir: str,
    *,
    default_model: str,
    default_effort: str,
    project: str | None = None,
) -> list[dict]:
    """Process any queued ack / claim / prompt-batch / release / sync-panel JSON job files atomically inside the daemon."""
    if not dispatch_dir:
        return []
    qdir = pathlib.Path(dispatch_dir).expanduser()
    if not qdir.exists():
        return []
    done_dir = qdir / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    processed: list[dict] = []
    for jf in sorted(qdir.glob("*.json")):
        try:
            spec = json.loads(jf.read_text())
        except Exception as exc:
            print(f"DISPATCH_QUEUE_BAD_JSON file={jf.name}: {exc}", file=sys.stderr, flush=True)
            continue
        job_proj = sanitize_project_name(spec.get("project") or project)
        out: dict = {"file": jf.name, "ts": int(time.time()), "project": job_proj}
        try:
            ack_targets = spec.get("ack") or []
            if ack_targets:
                targets = [resolve_target(t) for t in ack_targets]
                if job_proj:
                    for t in targets:
                        assert_project_ownership(t, job_proj, allow_claim_unnamed=True)
                scan = backend_scan(targets, spacing_ms=120)
                acked = []
                for r in scan:
                    if r.get("respId"):
                        mark_acked(r["acct"], r["convId"], r["respId"], r["name"])
                        acked.append({"name": r["name"], "respId": r["respId"]})
                out["acked"] = acked
            release_targets = spec.get("release") or []
            if release_targets:
                targets = [resolve_target(t) for t in release_targets]
                out["released"] = backend_release_workers(
                    targets,
                    project=job_proj,
                    delete_remote=bool(spec.get("delete_remote", True)),
                )
            claim_reqs = spec.get("claim") or []
            if claim_reqs:
                if not job_proj:
                    raise RuntimeError("dispatch queue 'claim' requires 'project' (or watcher --project)")
                out["claimed"] = backend_claim_and_start(
                    job_proj,
                    claim_reqs,
                    stagger_s=float(spec.get("stagger_s", 1.5)),
                    model=default_model,
                    effort=default_effort,
                    max_active_per_acct=int(spec.get("max_active_per_acct", 15)),
                )
            prompts = spec.get("prompts") or []
            if prompts:
                jobs = []
                for entry in prompts:
                    tgt = resolve_target(entry["target"])
                    if entry.get("continue"):
                        text = DEFAULT_CONTINUE_PROMPT
                    elif entry.get("file"):
                        text = pathlib.Path(entry["file"]).read_text()
                    else:
                        text = str(entry["text"])
                    jobs.append((tgt, text, entry.get("model", default_model), entry.get("effort", default_effort)))
                out["prompted"] = backend_prompt_batch(
                    jobs,
                    stagger_s=float(spec.get("stagger_s", 1.1)),
                    return_home=True,
                    model=default_model,
                    effort=default_effort,
                    project=job_proj,
                )
            if spec.get("sync_panel"):
                out["sync_panel"] = push_hydrated_state_to_panel(
                    project=job_proj,
                    include_free=True,
                    force_target=(job_proj is None),
                    replace=(job_proj is None),
                )
            out["ok"] = True
        except Exception as exc:
            out["ok"] = False
            out["err"] = str(exc)
        (done_dir / f"{jf.stem}.result.json").write_text(json.dumps(out, indent=2) + "\n")
        if jf.exists():
            jf.replace(done_dir / jf.name)
        print(
            f"DISPATCH_QUEUE_DONE file={jf.name} project={job_proj} ok={out.get('ok')} "
            f"acked={len(out.get('acked') or [])} claimed={len(out.get('claimed') or [])} "
            f"prompted={len(out.get('prompted') or [])} released={len(out.get('released') or [])}",
            file=sys.stderr,
            flush=True,
        )
        processed.append(out)
    return processed


def cmd_watch(args: argparse.Namespace) -> None:
    daemon_mode = bool(getattr(args, "daemon", False))
    project = sanitize_project_name(getattr(args, "project", None) or os.environ.get("GEMINI_PROJECT"))
    events_jsonl = str(getattr(args, "events_jsonl", "") or "")
    dispatch_dir = str(getattr(args, "dispatch_dir", "") or "")
    auto_download_dir = str(getattr(args, "auto_download_dir", "") or "")
    # Default per-project directories so multiple agy watchers never collide on queues or download paths
    if project:
        if not dispatch_dir:
            dispatch_dir = str(STATE_DIR / f"dispatch_{project}")
        if not auto_download_dir:
            auto_download_dir = f"/tmp/fleet_dl_{project}"
        if not events_jsonl:
            events_jsonl = f"/tmp/fleet_dl_{project}/events.jsonl"
    auto_resume_wait = not bool(getattr(args, "no_auto_resume_wait", False))
    auto_approve = not bool(getattr(args, "no_auto_approve", False))
    auto_resume = not bool(getattr(args, "no_auto_resume", False))
    auto_abort_zombies = not bool(getattr(args, "no_auto_abort_zombies", False))
    reap_idle_colab_secs = int(getattr(args, "reap_idle_colab_secs", 60) or 0)
    last_colab_reap_ts = 0.0
    deadline = float("inf") if daemon_mode else (time.time() + args.timeout)
    cycle = 0
    zombie_restarts: dict[str, int] = {}
    last_progress: dict[str, tuple[str | None, int]] = {}
    downloaded_keys: set[tuple[str, str]] = set()
    janitor_last_ts: dict[int, float] = {}
    acct_backoff_until: dict[int, float] = {}
    acct_1095_streak: dict[int, int] = {}
    pid_hold_seen_reqs: dict[int, set[str]] = {}
    print(
        f"WATCH_START project={project or '*'} daemon={daemon_mode} dispatch_dir={dispatch_dir} dl_dir={auto_download_dir}",
        file=sys.stderr,
        flush=True,
    )
    while time.time() < deadline:
        cycle += 1
        gate = check_hub_and_sorry_gate()
        if not gate.get("ok"):
            ev = {"event": "hub_blocked_requires_user", "project": project, "cycle": cycle, "gate": gate}
            print(json.dumps(ev, indent=2), flush=True)
            if events_jsonl:
                pathlib.Path(events_jsonl).parent.mkdir(parents=True, exist_ok=True)
                with open(events_jsonl, "a") as ef:
                    ef.write(json.dumps(ev) + "\n")
            if daemon_mode:
                time.sleep(30.0)
                continue
            return
        ensure_u0_hub_alive()
        if dispatch_dir:
            drain_dispatch_queue(dispatch_dir, default_model=args.model, default_effort=args.effort, project=project)
        try:
            all_items = load_tracked_conversations(project=project, include_free=False)
            free_items = load_tracked_conversations(project=None, include_free=True)
            free_only = [it for it in free_items if not it.get("convId")]
            st = load_state()
            convs = st.get("convs", {})
            if cycle > 1 and cycle % 4 != 1:
                items = [
                    it
                    for it in all_items
                    if convs.get(f"{it['acct']}:{it['convId']}", {}).get("kind") != "DONE_ACKED"
                ]
                if not items:
                    items = all_items
            else:
                items = all_items
            raw = backend_scan(items, spacing_ms=args.spacing_ms) if items else []
            enriched = classify_and_update_state(
                raw,
                zombie_mins=args.zombie_mins,
                zero_step_zombie_mins=args.zero_step_zombie_mins,
            ) if raw else []
            # Reset zombie restart counter whenever a worker genuinely advances turn/steps
            for r in enriched:
                cur_sig = (r.get("respId"), int(r.get("stepCount") or 0))
                prev_sig = last_progress.get(r["name"])
                if prev_sig is not None and prev_sig != cur_sig and r["kind"] == "LIVE":
                    zombie_restarts[r["name"]] = 0
                last_progress[r["name"]] = cur_sig
        except Exception as exc:
            msg = str(exc)
            if not isinstance(exc, subprocess.TimeoutExpired) and (
                "HUB_GATE_BLOCKED" in msg or "SORRY_REDIRECT" in msg
            ):
                ev = {"event": "hub_blocked_requires_user", "project": project, "cycle": cycle, "error": msg}
                print(json.dumps(ev, indent=2), flush=True)
                if events_jsonl:
                    pathlib.Path(events_jsonl).parent.mkdir(parents=True, exist_ok=True)
                    with open(events_jsonl, "a") as ef:
                        ef.write(json.dumps(ev) + "\n")
                if daemon_mode:
                    time.sleep(30.0)
                    continue
                return
            print(f"BACKEND_SCAN_ERR project={project or '*'} cycle={cycle}: {exc}", file=sys.stderr, flush=True)
            time.sleep(min(args.interval, max(1.0, deadline - time.time()) if not daemon_mode else args.interval))
            continue

        # 0. Pre-detect accounts needing an ENOSPC disk janitor OR a container-recycle cooldown on
        # PID exhaustion (`[Errno 11] Resource temporarily unavailable` — when /execute_bash cannot
        # even fork(), pinging the account keeps the broken container alive and prevents recycle!).
        now_ts = time.time()
        disk_hit_by_acct: dict[int, list[dict]] = {}
        pid_hit_by_acct: dict[int, list[dict]] = {}
        live_disk_stress_accts: set[int] = set()
        for r in enriched:
            rt = str(r.get("respTail") or "")
            ls = str(r.get("lastStep") or "")
            acct_i = int(r["acct"])
            if (PID_EXHAUST_RE.search(rt) or PID_EXHAUST_RE.search(ls)) and r["kind"] in ("DONE_RESUME", "DONE_WAIT") and not (r.get("dlUrls") or []):
                pid_hit_by_acct.setdefault(acct_i, []).append(r)
            hit = bool(DISK_FULL_RE.search(rt) or DISK_FULL_RE.search(ls))
            if not hit:
                continue
            if r["kind"] in ("DONE_RESUME", "DONE_WAIT") and not (r.get("dlUrls") or []):
                disk_hit_by_acct.setdefault(acct_i, []).append(r)
            elif r["kind"] == "LIVE" and int(r.get("ageSecs") or 0) >= 120:
                live_disk_stress_accts.add(acct_i)
        # On PID exhaustion (Errno 11), hold the account completely silent for 20 min so Google's
        # sandbox recycles the container (preserving /working_dir), THEN send ONE allowlist-guarded
        # post-recycle janitor probe (never re-holding on the same stale reqId!).
        for acct, pworkers in sorted(pid_hit_by_acct.items()):
            seen = pid_hold_seen_reqs.setdefault(acct, set())
            unseen = [r for r in pworkers if str(r.get("respId") or "") not in seen]
            min_age_s = min(int(r.get("ageSecs") or 0) for r in pworkers)
            if unseen and now_ts >= acct_backoff_until.get(acct, 0.0):
                for r in pworkers:
                    if r.get("respId"):
                        seen.add(str(r["respId"]))
                if min_age_s < 1200:
                    hold_s = max(60, 1200 - min_age_s)
                    acct_backoff_until[acct] = now_ts + hold_s
                    print(
                        f"BACKEND_PID_RECYCLE_HOLD project={project or '*'} cycle={cycle} acct=u{acct} hold_s={hold_s} min_age_s={min_age_s}",
                        file=sys.stderr,
                        flush=True,
                    )
            if now_ts < acct_backoff_until.get(acct, 0.0):
                for r in enriched:
                    if int(r["acct"]) == acct and r["kind"] in ("DONE_RESUME", "DONE_WAIT"):
                        rem = int(max(1, round(acct_backoff_until.get(acct, now_ts) - now_ts)))
                        r["lastStep"] = f"PID limit Errno 11 on u/{acct} — container recycle hold ({rem}s)"
            else:
                # Hold expired (or stale Errno 11 already >=20m silent): route ONE worker to run
                # the post-recycle janitor probe while keeping siblings quiet for that turn.
                disk_hit_by_acct.setdefault(acct, []).extend(pworkers)
        # If a LIVE worker has been stuck freeing disk space >=2m, pick any resumable sibling on that account
        for acct in sorted(live_disk_stress_accts):
            if acct not in disk_hit_by_acct:
                sibs = [
                    r for r in enriched
                    if int(r["acct"]) == acct
                    and r["kind"] in ("DONE_RESUME", "DONE_WAIT")
                    and not (r.get("dlUrls") or [])
                ]
                if sibs:
                    disk_hit_by_acct[acct] = sibs
        janitor_needed_accts: set[int] = set()
        janitor_jobs: list[tuple[dict, str]] = []
        for acct, dworkers in sorted(disk_hit_by_acct.items()):
            if now_ts < acct_backoff_until.get(acct, 0.0):
                continue
            if (now_ts - janitor_last_ts.get(acct, 0.0)) >= 600.0:
                janitor_needed_accts.add(acct)
                dworkers.sort(key=lambda r: (-int(r.get("ageSecs") or 0), r["name"]))
                jw = dworkers[0]
                janitor_jobs.append((jw, build_account_janitor_prompt(acct)))
                print(
                    f"BACKEND_AUTO_JANITOR project={project or '*'} cycle={cycle} acct=u{acct} worker={jw['name']}",
                    file=sys.stderr,
                    flush=True,
                )
        if janitor_jobs and auto_resume:
            jres = backend_prompt_batch(
                janitor_jobs,
                stagger_s=1.5,
                return_home=True,
                model=args.model,
                effort=args.effort,
                project=project,
            )
            for jr in jres:
                ja = int(jr.get("acct", -1))
                if jr.get("ok"):
                    janitor_last_ts[ja] = time.time()
                    for r in enriched:
                        if r["name"] == jr["name"]:
                            r["kind"] = "LIVE"
                            r["respId"] = (jr.get("send") or {}).get("reqId") or r.get("respId")
                            r["lastStep"] = "Running allowlist disk janitor…"
                elif "1095" in str((jr.get("send") or {}).get("errSnippet") or ""):
                    acct_backoff_until[ja] = time.time() + 45.0
            print(
                f"BACKEND_AUTO_JANITOR_DONE project={project or '*'} cycle={cycle} count={len(jres)} results={json.dumps(jres)}",
                file=sys.stderr,
                flush=True,
            )

        # 1. Immediately clear ALL pending approvals (skipping accounts currently running a fresh janitor or in 1095 backoff)
        approvals = [
            r for r in enriched
            if r["kind"] == "DONE_APPROVAL"
            and int(r["acct"]) not in janitor_needed_accts
            and time.time() >= acct_backoff_until.get(int(r["acct"]), 0.0)
        ]
        auto_approved_log = []
        if approvals and (auto_approve or auto_resume):
            picked_ap = approvals[:48]
            approved = backend_approve_batch(picked_ap, stagger_s=0.6, return_home=True, model=args.model, effort=args.effort)
            auto_approved_log = approved
            for ap in approved:
                if ap.get("ok"):
                    for r in enriched:
                        if r["name"] == ap["name"]:
                            r["kind"] = "LIVE"
                            r["respId"] = (ap.get("send") or {}).get("reqId") or r.get("respId")
                            r["lastStep"] = "Approved — running…"
                elif "1095" in str((ap.get("send") or {}).get("errSnippet") or ""):
                    acct_backoff_until[int(ap.get("acct", -1))] = time.time() + 30.0
            print(f"BACKEND_AUTO_APPROVED project={project or '*'} cycle={cycle} count={len(approved)} pending={len(approvals)-len(picked_ap)} results={json.dumps(approved)}", file=sys.stderr, flush=True)
            if any(x.get("blocked") for x in approved):
                ev = {"event": "hub_blocked_requires_user", "project": project, "cycle": cycle, "approved": approved}
                print(json.dumps(ev, indent=2), flush=True)
                if not daemon_mode:
                    return

        # 2. Immediately clear ALL DONE_RESUME (and empty-zip DONE_WAIT / failed-turn) workers via direct API injection
        resumes = [
            r for r in enriched
            if r["kind"] == "DONE_RESUME"
            or (auto_resume_wait and r["kind"] == "DONE_WAIT" and not (r.get("dlUrls") or []))
        ]
        pending_same_acct_resumes = 0
        auto_resumed_log = []
        if resumes and auto_resume:
            resumes.sort(key=lambda r: (-int(r.get("ageSecs") or 0), r["acct"], r["name"]))
            now_ts = time.time()
            jobs_rs: list[tuple[dict, str]] = []
            per_acct_sent: dict[int, int] = {}
            for r in resumes:
                if len(jobs_rs) >= 48:
                    break
                acct = int(r["acct"])
                if now_ts < acct_backoff_until.get(acct, 0.0):
                    continue
                if acct in janitor_needed_accts or (now_ts - janitor_last_ts.get(acct, 0.0)) < 120.0:
                    # Wait for the account's janitor to finish clearing /dev/vdb before resuming siblings
                    continue
                if per_acct_sent.get(acct, 0) >= 15:
                    # Allow up to 15 turn starts per healthy account per cycle (1095 short-circuits on 1st failure!)
                    continue
                per_acct_sent[acct] = per_acct_sent.get(acct, 0) + 1
                if r.get("isFailedTurn") or int(r.get("respLen") or 0) == 0:
                    prompt_txt = "Resume / Try again — " + DEFAULT_CONTINUE_PROMPT
                else:
                    prompt_txt = "Resume — " + DEFAULT_CONTINUE_PROMPT
                jobs_rs.append((r, prompt_txt))
            backed_off_resumes = sum(1 for r in resumes if now_ts < acct_backoff_until.get(int(r["acct"]), 0.0))
            pending_same_acct_resumes = max(0, len(resumes) - len(jobs_rs) - backed_off_resumes)
            resumed = (
                backend_prompt_batch(
                    jobs_rs,
                    stagger_s=0.35,
                    return_home=True,
                    model=args.model,
                    effort=args.effort,
                    project=project,
                    skip_pre_scan=True,
                    verify_delay_ms=1000,
                )
                if jobs_rs
                else []
            )
            hit_1095_accts: set[int] = set()
            for rs in resumed:
                ra = int(rs.get("acct", -1))
                if rs.get("ok"):
                    acct_1095_streak[ra] = 0
                elif not rs.get("skipped_1095") and "1095" in str((rs.get("send") or {}).get("errSnippet") or ""):
                    hit_1095_accts.add(ra)
            for ra in hit_1095_accts:
                streak = acct_1095_streak.get(ra, 0) + 1
                acct_1095_streak[ra] = streak
                backoff_s = min(300.0, 90.0 * (2 ** min(streak - 1, 2)))
                acct_backoff_until[ra] = time.time() + backoff_s
            auto_resumed_log = resumed
            for rs in resumed:
                if rs.get("ok"):
                    for r in enriched:
                        if r["name"] == rs["name"]:
                            r["kind"] = "LIVE"
                            r["respId"] = (rs.get("send") or {}).get("reqId") or r.get("respId")
                            r["lastStep"] = "Resumed — running…"
            # Annotate workers waiting on an account-level 1095 quota backoff so the UI shows why
            now_after = time.time()
            for r in enriched:
                until = acct_backoff_until.get(int(r["acct"]), 0.0)
                if now_after < until and r["kind"] in ("DONE_RESUME", "DONE_WAIT") and "PID limit" not in str(r.get("lastStep") or ""):
                    rem = int(max(1, round(until - now_after)))
                    r["lastStep"] = f"Quota 1095 on u/{r['acct']} (auto-retry in {rem}s)"
                    r["quota1095Until"] = int(until)
            print(f"BACKEND_AUTO_RESUMED project={project or '*'} cycle={cycle} count={len(resumed)} pending={pending_same_acct_resumes} results={json.dumps(resumed)}", file=sys.stderr, flush=True)
            if any(x.get("blocked") for x in resumed):
                ev = {"event": "hub_blocked_requires_user", "project": project, "cycle": cycle, "resumed": resumed}
                print(json.dumps(ev, indent=2), flush=True)
                if not daemon_mode:
                    return

        # 3. Recover ALL eligible zombies (NOT blocked by resumes/approvals on the same account!)
        zombies = [r for r in enriched if r["kind"] == "ZOMBIE"]
        aborted_z_log: list[dict] = []
        resumed_z_log: list[dict] = []
        stuck_repeat: list[dict] = []
        if zombies:
            stuck_repeat = [z for z in zombies if zombie_restarts.get(z["name"], 0) >= 5]
            eligible_z = [z for z in zombies if zombie_restarts.get(z["name"], 0) < 5]
            if auto_abort_zombies and eligible_z:
                by_a: dict[int, list[dict]] = {}
                for z in eligible_z:
                    by_a.setdefault(z["acct"], []).append(z)
                batch_z: list[dict] = []
                while by_a and len(batch_z) < 6:
                    for a in sorted(list(by_a.keys())):
                        batch_z.append(by_a[a].pop(0))
                        if not by_a[a]:
                            del by_a[a]
                        if len(batch_z) >= 6:
                            break
                for z in batch_z:
                    ares = backend_abort(z, resp_id=z.get("respId"), verify=False)
                    aborted_z_log.append({"name": z["name"], "acct": z["acct"], "convId": z["convId"], "abort": ares})
                    time.sleep(0.25)
                if auto_resume and batch_z:
                    ok_z = [z for z, a in zip(batch_z, aborted_z_log) if a["abort"].get("ok")]
                    if ok_z:
                        for z in ok_z:
                            zombie_restarts[z["name"]] = zombie_restarts.get(z["name"], 0) + 1
                        resumed_z_log = backend_prompt_batch(
                            [(z, "Resume / Try again — " + DEFAULT_CONTINUE_PROMPT) for z in ok_z],
                            stagger_s=0.35,
                            return_home=True,
                            model=args.model,
                            effort=args.effort,
                            project=project,
                            skip_pre_scan=True,
                            verify_delay_ms=1000,
                        )
                        for rz in resumed_z_log:
                            if rz.get("ok"):
                                for r in enriched:
                                    if r["name"] == rz["name"]:
                                        r["kind"] = "LIVE"
                                        r["respId"] = (rz.get("send") or {}).get("reqId") or r.get("respId")
                                        r["lastStep"] = "Recovered from zombie — running…"
                        print(f"BACKEND_ZOMBIE_RESUMED project={project or '*'} cycle={cycle} count={len(resumed_z_log)} pending={len(eligible_z)-len(batch_z)} results={json.dumps(resumed_z_log)}", file=sys.stderr, flush=True)
                        if any(x.get("blocked") for x in resumed_z_log):
                            ev = {"event": "hub_blocked_requires_user", "project": project, "cycle": cycle, "resumed": resumed_z_log}
                            print(json.dumps(ev, indent=2), flush=True)
                            if not daemon_mode:
                                return

        # Push updated live state directly to the Fleet Control Panel UI on every cycle
        # (Never send replace=True from a single-project watcher so sibling projects stay visible!)
        panel_rows = list(enriched) + (free_only if cycle == 1 or cycle % 4 == 1 else [])
        push_state_to_panel(
            panel_rows,
            force_target=(cycle == 1 and project is None),
            replace=(cycle == 1 and project is None and len(enriched) == len(all_items)),
            project=project,
        )

        # 4. Handle actionable completions (DONE+DL or remaining DONE_WAIT)
        actionable = [
            r for r in enriched
            if r["kind"] == "DONE+DL"
            or (r["kind"] == "DONE_WAIT" and not (auto_resume_wait and auto_resume and not (r.get("dlUrls") or [])))
            or (r["kind"] == "DONE_RESUME" and not auto_resume)
            or (r["kind"] == "DONE_APPROVAL" and not (auto_approve or auto_resume))
        ]
        if actionable:
            downloads = []
            if auto_download_dir:
                for r in actionable:
                    if r["kind"] == "DONE+DL":
                        dkey = (r["name"], str(r.get("respId") or ""))
                        if daemon_mode and dkey in downloaded_keys:
                            continue
                        ddir = os.path.join(auto_download_dir, f"harvest_{r['name']}")
                        dl = backend_download(r, ddir, ack=False)
                        if dl.get("ok"):
                            downloaded_keys.add(dkey)
                        downloads.append(dl)
            ev = {
                "event": "actionable",
                "project": project,
                "ts": int(time.time()),
                "cycle": cycle,
                "items": actionable,
                "downloads": downloads,
                "auto_approved": auto_approved_log,
                "auto_resumed": auto_resumed_log,
                "auto_zombies_resumed": resumed_z_log,
            }
            if daemon_mode:
                if downloads and events_jsonl:
                    pathlib.Path(events_jsonl).parent.mkdir(parents=True, exist_ok=True)
                    with open(events_jsonl, "a") as ef:
                        ef.write(json.dumps({"ts": ev["ts"], "project": project, "cycle": cycle, "downloads": downloads, "items": [{"name": it["name"], "kind": it["kind"], "respId": it.get("respId"), "zipNames": it.get("zipNames"), "respTail": (it.get("respTail") or "")[:200]} for it in actionable]}) + "\n")
                if downloads:
                    print(f"DAEMON_DOWNLOADS project={project or '*'} cycle={cycle} count={len(downloads)} files={[d.get('dest') for d in downloads]}", file=sys.stderr, flush=True)
            else:
                print(json.dumps(ev, indent=2), flush=True)
                return

        if not daemon_mode and zombies and (stuck_repeat or not auto_abort_zombies):
            print(json.dumps({"event": "zombies", "project": project, "cycle": cycle, "zombies": stuck_repeat or zombies, "aborted": aborted_z_log, "resumed": resumed_z_log}, indent=2), flush=True)
            return

        # 5. Automatic idle Colab VM reaper (ZERO standby VMs — tear down any unused Colab VM within <=60s!)
        if daemon_mode and reap_idle_colab_secs > 0 and (time.time() - last_colab_reap_ts) >= 30.0:
            last_colab_reap_ts = time.time()
            fr_py = pathlib.Path(__file__).resolve().parent / "fleet_resources.py"
            if fr_py.is_file():
                try:
                    cr = subprocess.run(
                        [sys.executable, str(fr_py), "colab", "reap", "--idle-secs", str(reap_idle_colab_secs), "--push-panel"],
                        capture_output=True,
                        text=True,
                        timeout=45,
                    )
                    if '"stopped": [' in (cr.stdout or "") and '"session"' in (cr.stdout or ""):
                        print(f"BACKEND_COLAB_REAPED project={project or '*'} cycle={cycle} out={cr.stdout.strip()[:400]}", file=sys.stderr, flush=True)
                except Exception as exc:
                    print(f"BACKEND_COLAB_REAP_ERR cycle={cycle}: {exc}", file=sys.stderr, flush=True)

        counts = {}
        for r in enriched:
            counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        print(
            f"BACKEND_HEARTBEAT project={project or '*'} cycle={cycle} total={len(enriched)} free={len(free_only)} "
            f"counts={counts} pending_resumes={pending_same_acct_resumes} stuck_zombies={len(stuck_repeat)}",
            file=sys.stderr,
            flush=True,
        )
        has_more_work = pending_same_acct_resumes > 0 or len(approvals) > len(auto_approved_log) or (len(zombies) > len(resumed_z_log) + len(stuck_repeat))
        eff_interval = 4.0 if has_more_work else float(args.interval)
        sleep_s = eff_interval if daemon_mode else min(eff_interval, max(1.0, deadline - time.time()))
        if sleep_s <= 0:
            break
        # During sleep, wake every 2s to drain queued dispatch jobs in near-realtime!
        sleep_end = time.time() + sleep_s
        while time.time() < sleep_end:
            if dispatch_dir:
                did = drain_dispatch_queue(dispatch_dir, default_model=args.model, default_effort=args.effort, project=project)
                if did:
                    # Push hydrated state (NEVER bare kind=UNKNOWN shells!)
                    push_hydrated_state_to_panel(project=project, include_free=True, force_target=False, replace=False)
            rem = sleep_end - time.time()
            if rem <= 0:
                break
            time.sleep(min(2.0, rem))

    print(json.dumps({"event": "timeout", "project": project, "cycles": cycle}), flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Direct-to-server multi-project Gemini Web controller (via single u0 hub).")
    p.add_argument("--project", default=os.environ.get("GEMINI_PROJECT"), help="Project namespace owning workers (enforces `# Project: <name>` and exclusive worker ownership).")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_scan = sub.add_parser("scan", help="Scan tracked conversations directly from Gemini backend.")
    sp_scan.add_argument("--json", action="store_true")
    sp_scan.add_argument("--zombie-mins", type=float, default=10.0)
    sp_scan.add_argument("--zero-step-zombie-mins", type=float, default=5.0)
    sp_scan.add_argument("--only", help="Comma-separated worker names to scan")
    sp_scan.add_argument("--project", default=None, help="Filter scan to one project")

    sp_dl = sub.add_parser("download", help="Direct-fetch latest .zip deliverable for a conversation across any account.")
    sp_dl.add_argument("target")
    sp_dl.add_argument("dest_dir")
    sp_dl.add_argument("--ack", action="store_true")

    sp_ab = sub.add_parser("abort", help="Directly abort a running/zombie turn via NkpXw (AbortGeneration).")
    sp_ab.add_argument("target")
    sp_ab.add_argument("--resp-id", default=None)
    sp_ab.add_argument("--no-verify", action="store_true")

    sp_ack = sub.add_parser("ack", help="Mark one or more targets' latest respId as acknowledged.")
    sp_ack.add_argument("targets", nargs="+")

    sp_rel = sub.add_parser("release", help="Close/delete Gemini session(s) and release worker slot(s) back to the unnamed FREE pool.")
    sp_rel.add_argument("targets", nargs="+")
    sp_rel.add_argument("--project", default=None)
    sp_rel.add_argument("--keep-remote", action="store_true", help="Do not call useDeleteConversationMutation remotely.")
    sp_rel.add_argument("--force", action="store_true", help="Bypass project ownership check.")

    sp_lf = sub.add_parser("list-free", help="List unnamed FREE worker slots available to claim by any agy instance.")
    sp_lf.add_argument("--acct", type=int, default=None)
    sp_lf.add_argument("--json", action="store_true")

    sp_cl = sub.add_parser("claim", help="Atomically claim unnamed FREE worker slot(s) for --project, prepend `# Project:`, and launch fresh sessions.")
    sp_cl.add_argument("jobs_json", help="Path to JSON file listing [{text|file, acct?, name?, model?, effort?}]")
    sp_cl.add_argument("--project", default=None)
    sp_cl.add_argument("--stagger-s", type=float, default=1.5)
    sp_cl.add_argument("--max-active-per-acct", type=int, default=15)
    sp_cl.add_argument("--model", default=DEFAULT_MODEL)
    sp_cl.add_argument("--effort", default=DEFAULT_EFFORT)

    sp_tag = sub.add_parser("tag-project", help="Tag existing active worker(s) with a project name.")
    sp_tag.add_argument("project_name")
    sp_tag.add_argument("targets", nargs="*")
    sp_tag.add_argument("--all-untagged", action="store_true")
    sp_tag.add_argument("--include-idle", action="store_true")

    sp_lc = sub.add_parser("list-convs", help="List conversations for an account via MaZiqc.")
    sp_lc.add_argument("acct", type=int)
    sp_lc.add_argument("--limit", type=int, default=20)

    sp_q = sub.add_parser("quota", help="Query backend Gxu budget via UsagePageRefetchQuery.")
    sp_q.add_argument("accts", nargs="*", type=int, default=[0, 1, 2, 3, 4, 6, 7, 8])

    sp_pr = sub.add_parser("prompt", help="Submit a prompt to a worker (claims & starts fresh session if slot is unnamed/FREE).")
    sp_pr.add_argument("target")
    sp_pr.add_argument("text", nargs="?", default=None)
    sp_pr.add_argument("--file", dest="prompt_file", default=None)
    sp_pr.add_argument("--continue", dest="use_continue", action="store_true")
    sp_pr.add_argument("--no-return-home", action="store_true")
    sp_pr.add_argument("--project", default=None)
    sp_pr.add_argument("--force", action="store_true")
    sp_pr.add_argument("--model", default=DEFAULT_MODEL, help="Model to select (default: 4 Neon)")
    sp_pr.add_argument("--effort", default=DEFAULT_EFFORT, help="Thinking effort to select (default: xhigh)")

    sp_pb = sub.add_parser("prompt-batch", help="Submit prompts to multiple targets from a JSON list of {target, text|file|continue, model?, effort?}.")
    sp_pb.add_argument("jobs_json", help="Path to JSON file listing [{target, text|file|continue, model?, effort?}]")
    sp_pb.add_argument("--stagger-s", type=float, default=7.0)
    sp_pb.add_argument("--project", default=None)
    sp_pb.add_argument("--force", action="store_true")
    sp_pb.add_argument("--model", default=DEFAULT_MODEL, help="Default model (default: 4 Neon)")
    sp_pb.add_argument("--effort", default=DEFAULT_EFFORT, help="Default thinking effort (default: xhigh)")

    sp_ap = sub.add_parser("approve", help="Approve Computer Use confirmation card(s) directly via GraphQL API (zero tabs).")
    sp_ap.add_argument("targets", nargs="+")
    sp_ap.add_argument("--project", default=None)
    sp_ap.add_argument("--model", default=DEFAULT_MODEL, help="Model to use (default: 4 Neon)")
    sp_ap.add_argument("--effort", default=DEFAULT_EFFORT, help="Thinking effort to use (default: high -> 4 Neon High)")

    sp_ae = sub.add_parser("audit-effort", help="Audit server-recorded model and thinkingLevel across all tracked workers.")
    sp_ae.add_argument("--project", default=None)
    sp_ae.add_argument("--json", action="store_true")

    sp_nw = sub.add_parser("new-worker", help="Create a brand-new Task worker conversation via direct GraphQL API (zero tabs).")
    sp_nw.add_argument("acct", type=int)
    sp_nw.add_argument("text", nargs="?", default=None)
    sp_nw.add_argument("--file", dest="prompt_file", default=None)
    sp_nw.add_argument("--name", default=None)
    sp_nw.add_argument("--project", default=None)
    sp_nw.add_argument("--model", default=DEFAULT_MODEL)
    sp_nw.add_argument("--effort", default=DEFAULT_EFFORT)
    sp_nw.add_argument("--no-register", action="store_true")
    sp_nw.add_argument("--force", action="store_true", help="Override the 15-worker per-account guard.")

    sp_w = sub.add_parser("watch", help="Direct backend watcher (multi-agy cooperative via --project <projName>).")
    sp_w.add_argument("--project", default=None, help="Only manage workers belonging to this project (and claim ONLY unnamed free workers).")
    sp_w.add_argument("--timeout", type=int, default=1800)
    sp_w.add_argument("--interval", type=int, default=12)
    sp_w.add_argument("--spacing-ms", type=int, default=500)
    sp_w.add_argument("--zombie-mins", type=float, default=12.0)
    sp_w.add_argument("--zero-step-zombie-mins", type=float, default=5.0)
    sp_w.add_argument("--auto-abort-zombies", action="store_true", default=True)
    sp_w.add_argument("--no-auto-abort-zombies", action="store_true")
    sp_w.add_argument("--auto-approve", action="store_true", default=True)
    sp_w.add_argument("--no-auto-approve", action="store_true")
    sp_w.add_argument("--auto-resume", action="store_true", default=True)
    sp_w.add_argument("--no-auto-resume", action="store_true")
    sp_w.add_argument("--auto-resume-wait", action="store_true", default=True, help="Also auto-resume empty-zip DONE_WAIT workers (default ON).")
    sp_w.add_argument("--no-auto-resume-wait", action="store_true")
    sp_w.add_argument("--reap-idle-colab-secs", type=int, default=60, help="Auto-reap unused Colab VMs (ALL shapes, zero standby) idle >= N seconds (0 disables; default 60s).")
    sp_w.add_argument("--auto-download-dir", default="")
    sp_w.add_argument("--daemon", action="store_true", help="Run continuously without exiting on downloads.")
    sp_w.add_argument("--events-jsonl", default="", help="Append JSONL download/blocker events to this file in --daemon mode.")
    sp_w.add_argument("--dispatch-dir", default="", help="Poll this directory for queued ack/claim/prompt/release JSON jobs in --daemon mode.")
    sp_w.add_argument("--model", default=DEFAULT_MODEL, help="Default model for auto-resumes (default: 4 Neon)")
    sp_w.add_argument("--effort", default=DEFAULT_EFFORT, help="Default effort for auto-resumes (default: xhigh)")

    sub.add_parser("sync-panel", help="Sync newly provisioned workers from Fleet Panel localStorage into sessions JSON.")

    args = p.parse_args()
    eff_project = sanitize_project_name(getattr(args, "project", None))
    if args.cmd == "scan":
        items = load_tracked_conversations(project=eff_project)
        if args.only:
            want = set(args.only.split(","))
            items = [i for i in items if i["name"] in want]
        res = classify_and_update_state(
            backend_scan(items),
            zombie_mins=args.zombie_mins,
            zero_step_zombie_mins=args.zero_step_zombie_mins,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            for r in res:
                age_m = r["ageSecs"] // 60
                sil_m = r["silentSecs"] // 60
                proj_tag = f"({r['project']})" if r.get("project") else "(unnamed)"
                print(
                    f"{r['name']:5s} {proj_tag:12s} [{r['kind']:10s}] age={age_m:4d}m sil={sil_m:3d}m steps={r.get('stepCount',0):3d} "
                    f"dls={len(r.get('dlUrls') or [])} zips={r.get('zipNames',[])[:2]}"
                )
                detail = r.get("respTail") if r.get("respLen", 0) > 0 else r.get("lastStep", "")
                if detail:
                    print(f"      {detail[:140]}")
    elif args.cmd == "download":
        print(json.dumps(backend_download(resolve_target(args.target), args.dest_dir, ack=args.ack), indent=2))
    elif args.cmd == "abort":
        print(json.dumps(backend_abort(resolve_target(args.target), resp_id=args.resp_id, verify=not args.no_verify), indent=2))
    elif args.cmd == "ack":
        targets = [resolve_target(t) for t in args.targets]
        scan = backend_scan(targets, spacing_ms=100)
        acked = []
        for r in scan:
            if r.get("respId"):
                mark_acked(r["acct"], r["convId"], r["respId"], r["name"])
                acked.append({"name": r["name"], "respId": r["respId"]})
        print(json.dumps({"acked": acked}, indent=2))
    elif args.cmd == "release":
        targets = [resolve_target(t) for t in args.targets]
        print(json.dumps(backend_release_workers(targets, project=eff_project, delete_remote=not args.keep_remote, force=args.force), indent=2))
    elif args.cmd == "list-free":
        free = list_free_slots(acct=args.acct)
        if args.json:
            print(json.dumps(free, indent=2))
        else:
            print(f"FREE_UNNAMED_SLOTS ({len(free)}):")
            for f in free:
                print(f"  {f['name']:6s} u/{f['acct']}  reason={f['freeReason']}")
    elif args.cmd == "claim":
        if not eff_project:
            raise SystemExit("claim requires --project <projName> (or GEMINI_PROJECT)")
        spec = json.loads(pathlib.Path(args.jobs_json).read_text())
        reqs = spec if isinstance(spec, list) else (spec.get("claim") or spec.get("jobs") or [])
        print(json.dumps(backend_claim_and_start(
            eff_project,
            reqs,
            stagger_s=args.stagger_s,
            model=args.model,
            effort=args.effort,
            max_active_per_acct=args.max_active_per_acct,
        ), indent=2))
    elif args.cmd == "tag-project":
        print(json.dumps(tag_project_sessions(
            args.project_name,
            targets=args.targets or None,
            all_untagged=args.all_untagged,
            active_only=not args.include_idle,
        ), indent=2))
    elif args.cmd == "list-convs":
        print(json.dumps(backend_list_convs(args.acct, args.limit), indent=2))
    elif args.cmd == "quota":
        print(json.dumps(backend_quota(args.accts), indent=2))
    elif args.cmd == "prompt":
        tgt = resolve_target(args.target)
        if args.use_continue:
            text = DEFAULT_CONTINUE_PROMPT
        elif args.prompt_file:
            text = pathlib.Path(args.prompt_file).read_text()
        elif args.text is not None:
            if args.text.startswith("@") and os.path.isfile(os.path.expanduser(args.text[1:])):
                text = pathlib.Path(os.path.expanduser(args.text[1:])).read_text()
            else:
                if "\n" not in args.text and (args.text.startswith("/") or args.text.startswith("~/")) and os.path.isfile(os.path.expanduser(args.text)):
                    raise SystemExit(f"Refusing to send local file path as literal prompt text: {args.text} (use --file or @{args.text})")
                text = args.text
        else:
            raise SystemExit("Provide text, --file <path>, or --continue")
        print(json.dumps(backend_prompt_batch([(tgt, text, args.model, args.effort)], return_home=not args.no_return_home, model=args.model, effort=args.effort, project=eff_project, force=args.force), indent=2))
    elif args.cmd == "prompt-batch":
        spec = json.loads(pathlib.Path(args.jobs_json).read_text())
        jobs = []
        for entry in spec:
            tgt = resolve_target(entry["target"])
            if entry.get("continue"):
                text = DEFAULT_CONTINUE_PROMPT
            elif entry.get("file"):
                text = pathlib.Path(entry["file"]).read_text()
            else:
                text = str(entry["text"])
            jobs.append((tgt, text, entry.get("model", args.model), entry.get("effort", args.effort)))
        print(json.dumps(backend_prompt_batch(jobs, stagger_s=args.stagger_s, return_home=True, model=args.model, effort=args.effort, project=eff_project, force=args.force), indent=2))
    elif args.cmd == "approve":
        targets = [resolve_target(t) for t in args.targets]
        if eff_project:
            for t in targets:
                assert_project_ownership(t, eff_project, allow_claim_unnamed=True)
        print(json.dumps(backend_approve_batch(targets, return_home=True, model=args.model, effort=args.effort), indent=2))
    elif args.cmd == "audit-effort":
        rows = backend_audit_effort(load_tracked_conversations(project=eff_project))
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            from collections import Counter
            c_live = Counter((r.get("modelAttr"), r.get("thinkingLevel")) for r in rows if r.get("finalResponse") is False)
            c_done = Counter((r.get("modelAttr"), r.get("thinkingLevel")) for r in rows if r.get("finalResponse") is not False)
            print("LIVE:", dict(c_live))
            print("DONE:", dict(c_done))
            low_live = [r["name"] for r in rows if r.get("finalResponse") is False and r.get("thinkingLevel") == "THINKING_LEVEL_STANDARD"]
            print(f"LIVE_ON_LOW ({len(low_live)}):", low_live)
    elif args.cmd == "new-worker":
        txt = pathlib.Path(args.prompt_file).read_text() if args.prompt_file else str(args.text or "")
        if not txt.strip():
            raise SystemExit("Provide prompt text or --file")
        print(json.dumps(backend_new_worker(args.acct, txt, name=args.name, model=args.model, effort=args.effort, register=not args.no_register, force=args.force, project=eff_project), indent=2))
    elif args.cmd == "watch":
        args.project = eff_project
        cmd_watch(args)
    elif args.cmd == "sync-panel":
        print(json.dumps(sync_from_panel(), indent=2))


if __name__ == "__main__":
    main()
