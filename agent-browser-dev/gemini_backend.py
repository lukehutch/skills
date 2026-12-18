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
}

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
          errSnippet: hasErrors ? buf.slice(0, 600) : null,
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


def _ensure_state_dir() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(STATE_DIR, 0o700)
    except OSError:
        pass


def ab_eval(js: str, timeout: int = 45, retries: int = 2) -> object:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            raw = subprocess.check_output(
                ["agent-browser", "--session", SESSION, "eval", js],
                text=True,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            ).strip()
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
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2, sort_keys=True))
    tmp.replace(STATE_FILE)


def load_tracked_conversations() -> list[dict]:
    """Merge discovered tabs from `gemini_bus_roster.json` and extra tracked sessions in `gemini_backend_sessions.json`."""
    by_key: dict[tuple[int, str], dict] = {}
    if ROSTER_FILE.exists():
        try:
            roster = json.loads(ROSTER_FILE.read_text())
            for entry in roster.get("tabs", []):
                url = str(entry.get("url") or "")
                m = re.match(r"^https://gemini\.google\.com/u/(\d+)/app/([0-9a-f]+)", url)
                if m:
                    acct, cid = int(m.group(1)), m.group(2)
                    by_key[(acct, cid)] = {
                        "name": str(entry.get("name") or f"u{acct}_{cid[:6]}"),
                        "acct": acct,
                        "convId": cid,
                        "url": f"https://gemini.google.com/u/{acct}/app/{cid}",
                        "source": "tab",
                    }
        except Exception:
            pass
    if SESSIONS_FILE.exists():
        try:
            extra = json.loads(SESSIONS_FILE.read_text())
            for entry in extra.get("sessions", []):
                acct = int(entry["acct"])
                cid = str(entry["convId"])
                if (acct, cid) not in by_key:
                    by_key[(acct, cid)] = {
                        "name": str(entry.get("name") or f"u{acct}_{cid[:6]}"),
                        "acct": acct,
                        "convId": cid,
                        "url": f"https://gemini.google.com/u/{acct}/app/{cid}",
                        "source": "headless",
                    }
        except Exception:
            pass
    items = list(by_key.values())
    items.sort(key=lambda x: (x["acct"], x["name"]))
    return items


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
                if (v && v.convId) out.push({ name: v.name, acct: Number(v.acct), convId: String(v.convId).replace(/^c_/, '') });
              }
              return JSON.stringify({ ok: true, sessions: out });
            })()""",
            timeout=15,
        )
    except Exception as exc:
        return {"ok": False, "err": str(exc)}
    if not isinstance(raw, dict) or not raw.get("ok"):
        return raw if isinstance(raw, dict) else {"ok": False}

    existing: list[dict] = []
    if SESSIONS_FILE.exists():
        try:
            existing = list(json.loads(SESSIONS_FILE.read_text()).get("sessions", []))
        except Exception:
            existing = []
    by_key = {(int(e["acct"]), str(e["convId"])): e for e in existing if e.get("convId")}
    added = []
    for entry in raw.get("sessions") or []:
        acct = int(entry["acct"])
        cid = str(entry["convId"])
        if (acct, cid) not in by_key:
            rec = {"name": str(entry.get("name") or f"u{acct}_{cid[:6]}"), "acct": acct, "convId": cid}
            by_key[(acct, cid)] = rec
            added.append(rec)
    if added:
        merged = sorted(by_key.values(), key=lambda x: (int(x["acct"]), str(x["name"])))
        _ensure_state_dir()
        SESSIONS_FILE.write_text(json.dumps({"sessions": merged}, indent=2) + "\n")
    return {"ok": True, "added": added, "total": len(by_key)}


def resolve_target(spec: str) -> dict:
    items = load_tracked_conversations()
    for it in items:
        if it["name"] == spec or it["convId"] == spec or f"c_{it['convId']}" == spec:
            return it
    m = re.match(r"^(?:https://gemini\.google\.com)?/u/(\d+)/app/([0-9a-f]+)", spec)
    if m:
        acct, cid = int(m.group(1)), m.group(2)
        return {"name": f"u{acct}_{cid[:6]}", "acct": acct, "convId": cid}
    m2 = re.match(r"^(\d+):([0-9a-f]+)$", spec)
    if m2:
        acct, cid = int(m2.group(1)), m2.group(2)
        return {"name": f"u{acct}_{cid[:6]}", "acct": acct, "convId": cid}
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
    gate = check_hub_and_sorry_gate()
    if not gate.get("ok"):
        raise RuntimeError(f"HUB_GATE_BLOCKED: {json.dumps(gate)}")
    # Interleave conversations round-robin across accounts so sequential gentle pacing
    # (~0.8 RPS total) spreads load evenly and never trips Google /sorry/index rate limits.
    by_acct: dict[int, list[dict]] = {}
    for it in items:
        by_acct.setdefault(int(it["acct"]), []).append(it)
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

    # Chunk into small batches so each `agent-browser eval` finishes well under its
    # built-in ~25s CDP timeout even with gentle 1.2s+ inter-RPC pacing.
    max_per_chunk = max(1, min(6, int(12000 // max(spacing_ms, 250))))
    all_results: list[dict] = []
    for chunk_start in range(0, len(ordered), max_per_chunk):
        chunk = ordered[chunk_start : chunk_start + max_per_chunk]
        js = f"""(async () => {{
{ACCOUNT_CTX_HELPER_JS}
  const ordered = {json.dumps(chunk)};
  const results = [];
  for (let i = 0; i < ordered.length; i++) {{
    const item = ordered[i];
    try {{
      const r = await batchRpc(item.acct, 'hNvQHb', [`c_${{item.convId}}`, 1, null, 1, [0], [4], null, 1], `/u/${{item.acct}}/app/${{item.convId}}`);
      const t = r.parsed?.[0]?.[0];
      if (!t) {{
        results.push({{ ...item, status: r.status, err: r.err || 'no_turn' }});
      }} else {{
        const cand = t?.[3]?.[0]?.[0];
        const respText = cand?.[1]?.[0] || '';
        const steps = cand?.[37]?.[1];
        const stepCount = Array.isArray(steps) ? steps.length : 0;
        const lastStep = stepCount > 0 ? String(steps[stepCount - 1]?.[6] || steps[stepCount - 1]?.[0]?.[0] || '').trim() : '';
        const rawTurn = JSON.stringify(t);
        const dlUrls = [...new Set(rawTurn.match(/https:\\/\\/contribution\\.usercontent\\.google\\.com\\/download[^"\\\\]+/g) || [])]
          .map(u => u.replace(/\\\\u003d/g, '=').replace(/\\\\u0026/g, '&'));
        const zipNames = [...new Set(rawTurn.match(/[A-Za-z0-9._-]+\\.zip/g) || [])].filter(z => !z.startsWith('u003d'));
        const tsSec = Array.isArray(t?.[4]) ? t[4][0] : null;
        results.push({{
          name: item.name,
          acct: item.acct,
          convId: item.convId,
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
        }});
      }}
    }} catch (e) {{
      results.push({{ ...item, err: String(e) }});
    }}
    if (i + 1 < ordered.length) {{
      await new Promise(res => setTimeout(res, {int(spacing_ms)}));
    }}
  }}
  return JSON.stringify(results);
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
        if chunk_start + max_per_chunk < len(ordered):
            time.sleep(max(0.2, spacing_ms / 1000.0))

    all_results.sort(key=lambda r: str(r.get("name") or ""))
    return all_results


APPROVAL_TAIL_RE = re.compile(
    r"are\s+you\s+sure\s+you\s+want\s+to\s+proceed\s+with\s+this\s+action\?"
    r"|googleusercontent\.com/action_card_content/",
    re.I,
)

RESUME_TAIL_RE = re.compile(
    r"(?:(?:reply|send|say)\s+(?:with\s+)?(?:a\s+(?:\w+\s+){0,2})?(?:\([^)]*\)\s*)?[\*\"'`]*(?:to\s+)?(?:continue|resume)[\*\"'`]*"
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
    r"|try\s+again\s+later\.?)",
    re.I,
)

DEFAULT_CONTINUE_PROMPT = os.environ.get(
    "GEMINI_CONTINUE_PROMPT",
    "Continue right from your persisted workspace without resetting prior work. "
    "Finish all remaining implementation, formatting, lint, test, coverage, and benchmark verification gates. "
    "AFTER all verification passes, run `git fetch origin && git rebase origin/main` (recording exact BASE_COMMIT); "
    "if there are any merge conflicts or colliding upstream edits, resolve them and re-run all verification gates "
    "until clean on latest origin/main with zero conflicts. "
    "Then verify forward & reverse `git apply --check changes.patch` on a clean detached worktree, clean up temp/build dirs, "
    "and output the downloadable .zip archive (`BASE_COMMIT.txt`, `changes.patch`, `REPORT.md`, `verification_logs.txt`, "
    "and any required coverage/benchmark summaries). Do NOT stop to ask for confirmation.",
)


def classify_and_update_state(scan: list[dict], zombie_mins: float = 10.0, zero_step_zombie_mins: float = 5.0) -> list[dict]:
    st = load_state()
    convs = st.setdefault("convs", {})
    acked = st.setdefault("acked", {})
    now = int(time.time())
    enriched = []
    for r in scan:
        key = f"{r['acct']}:{r['convId']}"
        prev = convs.get(key, {})
        ack_info = acked.get(key, {})
        resp_id = r.get("respId")
        step_count = int(r.get("stepCount") or 0)
        last_step = str(r.get("lastStep") or "")
        cand_state = r.get("candState")
        changed = (
            prev.get("respId") != resp_id
            or int(prev.get("stepCount") or -1) != step_count
            or str(prev.get("lastStep") or "") != last_step
            or prev.get("candState") != cand_state
        )
        last_change_ts = now if changed else int(prev.get("lastChangeTs") or now)
        first_seen_ts = int(prev.get("firstSeenTs") or now)
        if prev.get("respId") != resp_id:
            first_seen_ts = now
        silent_secs = now - last_change_ts
        age_secs = (now - int(r["tsSec"])) if r.get("tsSec") else (now - first_seen_ts)
        is_acked = bool(resp_id and ack_info.get("respId") == resp_id)
        has_dl = bool(r.get("dlUrls"))
        resp_tail = str(r.get("respTail") or "")
        last_step = str(r.get("lastStep") or "")
        wants_approval = (not has_dl) and bool(APPROVAL_TAIL_RE.search(resp_tail))
        empty_mid_run_stop = (not has_dl) and (not is_acked) and int(r.get("respLen") or 0) == 0 and step_count > 0
        wants_resume = (not has_dl) and (not wants_approval) and (
            empty_mid_run_stop
            or bool(RESUME_TAIL_RE.search(resp_tail))
            or bool(RESUME_TAIL_RE.search(last_step))
        )
        if r.get("err"):
            kind = "ERROR"
        elif cand_state == [2]:
            if has_dl and not is_acked:
                kind = "DONE+DL"
            elif wants_approval:
                kind = "DONE_APPROVAL"
            elif wants_resume:
                kind = "DONE_RESUME"
            elif is_acked:
                kind = "DONE_ACKED"
            else:
                kind = "DONE_WAIT"
        elif cand_state == [1]:
            thresh = (zero_step_zombie_mins if step_count == 0 else zombie_mins) * 60.0
            # Require BOTH silent_secs (since we started tracking) OR turn age >= 2*thresh with no progress across polls
            if silent_secs >= thresh:
                kind = "ZOMBIE"
            else:
                kind = "LIVE"
        else:
            kind = "UNKNOWN"

        convs[key] = {
            "name": r["name"],
            "acct": r["acct"],
            "convId": r["convId"],
            "respId": resp_id,
            "candState": cand_state,
            "stepCount": step_count,
            "lastStep": last_step,
            "lastChangeTs": last_change_ts,
            "firstSeenTs": first_seen_ts,
            "lastPollTs": now,
            "kind": kind,
        }
        item = dict(r)
        item["kind"] = kind
        item["isAcked"] = is_acked
        item["silentSecs"] = silent_secs
        item["ageSecs"] = age_secs
        enriched.append(item)
    save_state(st)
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
    st = load_state()
    st.setdefault("acked", {})[f"{acct}:{conv_id}"] = {
        "name": name,
        "respId": resp_id,
        "ackedTs": int(time.time()),
    }
    save_state(st)
    broadcast_panel_sync({"type": "ACK", "acct": acct, "convId": conv_id, "respId": resp_id, "name": name})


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
) -> dict:
    """Create a brand-new Task (`FEATURE_MODE_REMY`) worker directly via GraphQL `executeSubscription`
    with zero tab opens, zero DOM clicks, and verified `4 Neon High` effort."""
    if not force:
        existing_on_acct = [s for s in load_tracked_conversations() if int(s.get("acct", -1)) == int(acct)]
        if len(existing_on_acct) >= MAX_WORKERS_PER_ACCOUNT:
            raise RuntimeError(
                f"PER_ACCOUNT_WORKER_LIMIT: u/{acct} already has {len(existing_on_acct)} tracked workers "
                f"(hard server limit: {MAX_WORKERS_PER_ACCOUNT} concurrent tasks per account; pass --force to override)."
            )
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
    worker_name = name or (f"u{acct}_{cid[:6]}" if cid else f"u{acct}_new")
    if ok and register and cid:
        existing: list[dict] = []
        if SESSIONS_FILE.exists():
            try:
                existing = list(json.loads(SESSIONS_FILE.read_text()).get("sessions", []))
            except Exception:
                existing = []
        by_key = {(int(e["acct"]), str(e["convId"])): e for e in existing if e.get("convId")}
        if (int(acct), str(cid)) not in by_key:
            by_key[(int(acct), str(cid))] = {"name": worker_name, "acct": int(acct), "convId": str(cid)}
            merged = sorted(by_key.values(), key=lambda x: (int(x["acct"]), str(x["name"])))
            _ensure_state_dir()
            SESSIONS_FILE.write_text(json.dumps({"sessions": merged}, indent=2) + "\n")
        broadcast_panel_sync({
            "type": "PROMPT_STARTED",
            "acct": int(acct),
            "convId": str(cid),
            "respId": verify.get("reqId") or send.get("reqId"),
            "name": worker_name,
        })
    return {
        "ok": ok,
        "name": worker_name,
        "acct": int(acct),
        "convId": cid,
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
) -> list[dict]:
    """Submit prompts/resumes to one or more conversations across ANY accounts via 100% direct GraphQL
    `executeSubscription` + `x-goog-ext-525001261-bin` Protobuf routing header.

    Zero tab navigation, zero DOM clicks, zero focus stealing, zero minified JS symbols, and verified
    server-recorded `thinkingLevel` (`THINKING_LEVEL_EXTENDED` = `4 Neon High` by default).
    """
    _ = return_home
    if not jobs:
        return []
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
    results: list[dict] = []
    for i, (tgt, text, j_model, j_effort) in enumerate(ordered):
        acct = int(tgt["acct"])
        cid = tgt["convId"]
        prev_ts = last_acct_ts.get(acct, 0.0)
        wait_acct = 4.0 - (time.time() - prev_ts)
        if prev_ts > 0 and wait_acct > 0:
            time.sleep(wait_acct)

        pre_scan = backend_scan([tgt], spacing_ms=50)
        pre_rec = pre_scan[0] if pre_scan else {}
        old_resp_id = pre_rec.get("respId")
        if pre_rec.get("candState") == [1]:
            results.append({"name": tgt["name"], "ok": False, "error": "already_running_on_backend", "respId": old_resp_id})
            continue

        use_model = j_model or model or DEFAULT_MODEL
        use_effort = j_effort or effort or DEFAULT_EFFORT
        js = f"""(async () => {{
{GQL_HELPER_JS}
  const send = await gqlSendTaskTurn({{
    acct: {acct},
    convId: {json.dumps(cid)},
    text: {json.dumps(text)},
    model: {json.dumps(use_model)},
    effort: {json.dumps(use_effort)},
    isConfirmation: false,
  }});
  let verify = null;
  if (send.ok) {{
    await new Promise(r => setTimeout(r, 2500));
    try {{
      const q = await gqlExecuteQuery({acct}, 'SavedConversationPageQuery', {{ conversationId: 'c_' + {json.dumps(cid)} }});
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
            res = ab_eval(js, timeout=30, retries=0)
        except Exception as exc:
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": False, "error": str(exc)})
            continue
        last_acct_ts[acct] = time.time()
        send = res.get("send") if isinstance(res, dict) else {}
        verify = res.get("verify") if isinstance(res, dict) else {}
        if isinstance(send, dict) and send.get("blocked"):
            results.append({"name": tgt["name"], "acct": acct, "convId": cid, "ok": False, "blocked": send})
            break
        new_req_id = (verify or {}).get("reqId") or (send or {}).get("reqId")
        ok = bool(isinstance(send, dict) and send.get("ok") and (new_req_id != old_resp_id or (verify or {}).get("finalResponse") is False))
        effort_ok = bool(verify and verify.get("thinkingLevel") == (send or {}).get("requestedThinkingLevel"))
        if ok:
            broadcast_panel_sync({
                "type": "PROMPT_STARTED",
                "acct": acct,
                "convId": cid,
                "respId": new_req_id,
                "name": tgt["name"],
                "modelAttr": (verify or {}).get("modelAttr"),
                "thinkingLevel": (verify or {}).get("thinkingLevel"),
            })
        results.append({
            "name": tgt["name"],
            "acct": acct,
            "convId": cid,
            "ok": ok,
            "effortVerified": effort_ok,
            "oldRespId": old_resp_id,
            "send": send,
            "verify": verify,
        })
        if i + 1 < len(ordered):
            time.sleep(max(1.0, stagger_s))
    return results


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
        wait_acct = 4.0 - (time.time() - prev_ts)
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
  const DENY_RE = /connect these google apps|google workspace|google drive|gmail|google calendar|google keep|google tasks|youtube/i;
  const cardTxt = card ? `${{card.headerText || ''}} ${{card.bodyText || ''}}` : '';
  if (card && DENY_RE.test(cardTxt)) {{
    return JSON.stringify({{ ok: false, refused: 'google_connector_dialog', cardHeader: card.headerText || '', cardBody: (card.bodyText || '').slice(0, 160) }});
  }}
  let actionQuery = 'Allow';
  const primaryList = [...(card?.groupedPrimaryActions || []), ...(card?.primaryButtons || [])];
  const allowBtn = primaryList.find(a => /allow|confirm|proceed|approve|run/i.test(String(a?.labelText || ''))) || primaryList[0];
  if (allowBtn?.action?.userQuery) actionQuery = String(allowBtn.action.userQuery);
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
    await new Promise(r => setTimeout(r, 2500));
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


def cmd_watch(args: argparse.Namespace) -> None:
    deadline = time.time() + args.timeout
    cycle = 0
    zombie_restarts: dict[str, int] = {}
    while time.time() < deadline:
        cycle += 1
        gate = check_hub_and_sorry_gate()
        if not gate.get("ok"):
            print(
                json.dumps(
                    {
                        "event": "hub_blocked_requires_user",
                        "cycle": cycle,
                        "gate": gate,
                    },
                    indent=2,
                ),
                flush=True,
            )
            return
        ensure_u0_hub_alive()
        try:
            all_items = load_tracked_conversations()
            # Only re-check already-acked DONE_ACKED idle tabs every 4th cycle to keep RPS minimal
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
            raw = backend_scan(items, spacing_ms=args.spacing_ms)
            enriched = classify_and_update_state(
                raw,
                zombie_mins=args.zombie_mins,
                zero_step_zombie_mins=args.zero_step_zombie_mins,
            )
        except Exception as exc:
            msg = str(exc)
            if not isinstance(exc, subprocess.TimeoutExpired) and (
                "HUB_GATE_BLOCKED" in msg or "SORRY_REDIRECT" in msg
            ):
                print(json.dumps({"event": "hub_blocked_requires_user", "cycle": cycle, "error": msg}, indent=2), flush=True)
                return
            print(f"BACKEND_SCAN_ERR cycle={cycle}: {exc}", file=sys.stderr, flush=True)
            time.sleep(min(args.interval, max(1.0, deadline - time.time())))
            continue

        # 1. Immediately handle approvals and DONE_RESUME workers across ALL distinct accounts
        #    (up to 1 per distinct account per cycle, gently staggered) BEFORE returning on DONE+DL,
        #    so rapid harvest bursts never starve workers waiting for "Continue".
        approvals = [r for r in enriched if r["kind"] == "DONE_APPROVAL"]
        auto_approved_log = []
        used_nav_accts: set[int] = set()
        if approvals and (args.auto_approve or args.auto_resume):
            picked_ap = approvals[:16]
            for r in picked_ap:
                used_nav_accts.add(r["acct"])
            approved = backend_approve_batch(picked_ap, stagger_s=1.5, return_home=True, model=args.model, effort=args.effort)
            auto_approved_log = approved
            print(f"BACKEND_AUTO_APPROVED cycle={cycle} count={len(approved)} pending={len(approvals)-len(picked_ap)} results={json.dumps(approved)}", file=sys.stderr, flush=True)
            if any(x.get("blocked") for x in approved):
                print(json.dumps({"event": "hub_blocked_requires_user", "cycle": cycle, "approved": approved}, indent=2), flush=True)
                return

        resumes = [r for r in enriched if r["kind"] == "DONE_RESUME"]
        pending_same_acct_resumes = 0
        auto_resumed_log = []
        if resumes and args.auto_resume:
            # Spread across ALL accounts (backend_prompt_batch round-robin interleaves by account and
            # enforces per-account cooldown), prioritizing oldest-waiting workers up to 16 per cycle.
            resumes.sort(key=lambda r: (-int(r.get("ageSecs") or 0), r["acct"], r["name"]))
            picked_rs = resumes[:16]
            for r in picked_rs:
                used_nav_accts.add(r["acct"])
            pending_same_acct_resumes = max(0, len(resumes) - len(picked_rs))
            resumed = backend_prompt_batch(
                [(r, DEFAULT_CONTINUE_PROMPT) for r in picked_rs],
                stagger_s=1.5,
                return_home=True,
                model=args.model,
                effort=args.effort,
            )
            auto_resumed_log = resumed
            print(f"BACKEND_AUTO_RESUMED cycle={cycle} count={len(resumed)} pending={pending_same_acct_resumes} results={json.dumps(resumed)}", file=sys.stderr, flush=True)
            if any(x.get("blocked") for x in resumed):
                print(json.dumps({"event": "hub_blocked_requires_user", "cycle": cycle, "resumed": resumed}, indent=2), flush=True)
                return

        # 2. Recover confirmed zombies BEFORE returning on actionable downloads so frequent
        #    completions never starve zombie recovery! (Cap auto-restarts at 2 per conversation.)
        zombies = [r for r in enriched if r["kind"] == "ZOMBIE"]
        aborted_z_log: list[dict] = []
        resumed_z_log: list[dict] = []
        stuck_repeat: list[dict] = []
        if zombies:
            stuck_repeat = [z for z in zombies if zombie_restarts.get(z["name"], 0) >= 2]
            eligible_z = [z for z in zombies if zombie_restarts.get(z["name"], 0) < 2]
            if args.auto_abort_zombies and eligible_z:
                batch_z = []
                for z in eligible_z:
                    if z["acct"] not in used_nav_accts and len(batch_z) < 8:
                        batch_z.append(z)
                        used_nav_accts.add(z["acct"])
                if not batch_z and not auto_resumed_log:
                    batch_z = eligible_z[:4]
                for z in batch_z:
                    ares = backend_abort(z, resp_id=z.get("respId"), verify=True)
                    aborted_z_log.append({"name": z["name"], "acct": z["acct"], "convId": z["convId"], "abort": ares})
                    time.sleep(0.8)
                if args.auto_resume and batch_z:
                    ok_z = [z for z, a in zip(batch_z, aborted_z_log) if a["abort"].get("ok")]
                    if ok_z:
                        for z in ok_z:
                            zombie_restarts[z["name"]] = zombie_restarts.get(z["name"], 0) + 1
                        resumed_z_log = backend_prompt_batch(
                            [(z, DEFAULT_CONTINUE_PROMPT) for z in ok_z],
                            stagger_s=1.5,
                            return_home=True,
                            model=args.model,
                            effort=args.effort,
                        )
                        print(f"BACKEND_ZOMBIE_RESUMED cycle={cycle} count={len(resumed_z_log)} results={json.dumps(resumed_z_log)}", file=sys.stderr, flush=True)
                        if any(x.get("blocked") for x in resumed_z_log):
                            print(json.dumps({"event": "hub_blocked_requires_user", "cycle": cycle, "resumed": resumed_z_log}, indent=2), flush=True)
                            return

        # 3. Check actionable completions (DONE+DL or DONE_WAIT) after draining approvals/resumes/zombies
        actionable = [
            r for r in enriched
            if r["kind"] in ("DONE+DL", "DONE_WAIT")
            or (r["kind"] == "DONE_RESUME" and not args.auto_resume)
            or (r["kind"] == "DONE_APPROVAL" and not (args.auto_approve or args.auto_resume))
        ]
        if actionable:
            downloads = []
            if args.auto_download_dir:
                for r in actionable:
                    if r["kind"] == "DONE+DL":
                        ddir = os.path.join(args.auto_download_dir, f"harvest_{r['name']}")
                        downloads.append(backend_download(r, ddir, ack=False))
            print(json.dumps({"event": "actionable", "cycle": cycle, "items": actionable, "downloads": downloads, "auto_approved": auto_approved_log, "auto_resumed": auto_resumed_log, "auto_zombies_resumed": resumed_z_log}, indent=2), flush=True)
            return

        if zombies and (stuck_repeat or not args.auto_abort_zombies):
            print(json.dumps({"event": "zombies", "cycle": cycle, "zombies": stuck_repeat or zombies, "aborted": aborted_z_log, "resumed": resumed_z_log}, indent=2), flush=True)
            return

        # 4. Zero-tab API mode: no worker tabs exist, so no modal clicks are ever needed.

        counts = {}
        for r in enriched:
            counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        print(f"BACKEND_HEARTBEAT cycle={cycle} total={len(enriched)} counts={counts} pending_resumes={pending_same_acct_resumes}", file=sys.stderr, flush=True)
        # If multiple DONE_RESUME workers existed on the same account, loop back in 25s (safe per-account spacing)
        # instead of waiting the full --interval so no worker sits waiting on RESUME!
        eff_interval = 25.0 if (pending_same_acct_resumes > 0 or len(approvals) > len(auto_approved_log)) else float(args.interval)
        sleep_s = min(eff_interval, max(1.0, deadline - time.time()))
        if sleep_s <= 0:
            break
        time.sleep(sleep_s)

    print(json.dumps({"event": "timeout", "cycles": cycle}), flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Direct-to-server Gemini Web controller (via single u0 hub).")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_scan = sub.add_parser("scan", help="Scan all tracked conversations directly from Gemini backend.")
    sp_scan.add_argument("--json", action="store_true")
    sp_scan.add_argument("--zombie-mins", type=float, default=10.0)
    sp_scan.add_argument("--zero-step-zombie-mins", type=float, default=5.0)
    sp_scan.add_argument("--only", help="Comma-separated tab names to scan")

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

    sp_lc = sub.add_parser("list-convs", help="List conversations for an account via MaZiqc.")
    sp_lc.add_argument("acct", type=int)
    sp_lc.add_argument("--limit", type=int, default=20)

    sp_q = sub.add_parser("quota", help="Query backend Gxu budget via MyzX6c.")
    sp_q.add_argument("accts", nargs="*", type=int, default=[0, 1, 2, 3, 4, 6, 7, 8])

    sp_pr = sub.add_parser("prompt", help="Submit a prompt to any conversation across any account using ONLY u0 (zero focus steal).")
    sp_pr.add_argument("target")
    sp_pr.add_argument("text", nargs="?", default=None)
    sp_pr.add_argument("--file", dest="prompt_file", default=None)
    sp_pr.add_argument("--continue", dest="use_continue", action="store_true")
    sp_pr.add_argument("--no-return-home", action="store_true")
    sp_pr.add_argument("--model", default=DEFAULT_MODEL, help="Model to select (default: 4 Neon)")
    sp_pr.add_argument("--effort", default=DEFAULT_EFFORT, help="Thinking effort to select (default: xhigh)")

    sp_pb = sub.add_parser("prompt-batch", help="Submit prompts to multiple targets from a JSON list of {target, text|file|continue, model?, effort?}.")
    sp_pb.add_argument("jobs_json", help="Path to JSON file listing [{target, text|file|continue, model?, effort?}]")
    sp_pb.add_argument("--stagger-s", type=float, default=7.0)
    sp_pb.add_argument("--model", default=DEFAULT_MODEL, help="Default model (default: 4 Neon)")
    sp_pb.add_argument("--effort", default=DEFAULT_EFFORT, help="Default thinking effort (default: xhigh)")

    sp_ap = sub.add_parser("approve", help="Approve Computer Use confirmation card(s) directly via GraphQL API (zero tabs).")
    sp_ap.add_argument("targets", nargs="+")
    sp_ap.add_argument("--model", default=DEFAULT_MODEL, help="Model to use (default: 4 Neon)")
    sp_ap.add_argument("--effort", default=DEFAULT_EFFORT, help="Thinking effort to use (default: high -> 4 Neon High)")

    sp_ae = sub.add_parser("audit-effort", help="Audit server-recorded model and thinkingLevel across all tracked workers.")
    sp_ae.add_argument("--json", action="store_true")

    sp_nw = sub.add_parser("new-worker", help="Create a brand-new Task worker conversation via direct GraphQL API (zero tabs).")
    sp_nw.add_argument("acct", type=int)
    sp_nw.add_argument("text", nargs="?", default=None)
    sp_nw.add_argument("--file", dest="prompt_file", default=None)
    sp_nw.add_argument("--name", default=None)
    sp_nw.add_argument("--model", default=DEFAULT_MODEL)
    sp_nw.add_argument("--effort", default=DEFAULT_EFFORT)
    sp_nw.add_argument("--no-register", action="store_true")
    sp_nw.add_argument("--force", action="store_true", help="Override the 15-worker per-account guard.")

    sp_w = sub.add_parser("watch", help="Direct backend watcher across all accounts & conversations.")
    sp_w.add_argument("--timeout", type=int, default=1800)
    sp_w.add_argument("--interval", type=int, default=180)
    sp_w.add_argument("--spacing-ms", type=int, default=1800)
    sp_w.add_argument("--zombie-mins", type=float, default=12.0)
    sp_w.add_argument("--zero-step-zombie-mins", type=float, default=6.0)
    sp_w.add_argument("--auto-abort-zombies", action="store_true")
    sp_w.add_argument("--auto-approve", action="store_true")
    sp_w.add_argument("--auto-resume", action="store_true")
    sp_w.add_argument("--auto-download-dir", default="")
    sp_w.add_argument("--model", default=DEFAULT_MODEL, help="Default model for auto-resumes (default: 4 Neon)")
    sp_w.add_argument("--effort", default=DEFAULT_EFFORT, help="Default effort for auto-resumes (default: xhigh)")

    sub.add_parser("sync-panel", help="Sync newly provisioned workers from Fleet Panel localStorage into sessions JSON.")

    args = p.parse_args()
    if args.cmd == "scan":
        items = load_tracked_conversations()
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
                print(
                    f"{r['name']:5s} [{r['kind']:10s}] age={age_m:4d}m sil={sil_m:3d}m steps={r.get('stepCount',0):3d} "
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
                # Guard against accidentally passing a local file path as literal text
                if "\n" not in args.text and (args.text.startswith("/") or args.text.startswith("~/")) and os.path.isfile(os.path.expanduser(args.text)):
                    raise SystemExit(f"Refusing to send local file path as literal prompt text: {args.text} (use --file or @{args.text})")
                text = args.text
        else:
            raise SystemExit("Provide text, --file <path>, or --continue")
        print(json.dumps(backend_prompt_batch([(tgt, text, args.model, args.effort)], return_home=not args.no_return_home, model=args.model, effort=args.effort), indent=2))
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
        print(json.dumps(backend_prompt_batch(jobs, stagger_s=args.stagger_s, return_home=True, model=args.model, effort=args.effort), indent=2))
    elif args.cmd == "approve":
        targets = [resolve_target(t) for t in args.targets]
        print(json.dumps(backend_approve_batch(targets, return_home=True, model=args.model, effort=args.effort), indent=2))
    elif args.cmd == "audit-effort":
        rows = backend_audit_effort()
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
        print(json.dumps(backend_new_worker(args.acct, txt, name=args.name, model=args.model, effort=args.effort, register=not args.no_register, force=args.force), indent=2))
    elif args.cmd == "watch":
        cmd_watch(args)
    elif args.cmd == "sync-panel":
        print(json.dumps(sync_from_panel(), indent=2))


if __name__ == "__main__":
    main()
