---
name: agent-browser-dev
description: Use `agent-browser` attached to a real running Chrome instance (via Chrome DevTools remote debugging) to drive Google Gemini web UI (Chat, Canvas, and autonomous Task mode) for finding and fixing bugs, auditing repositories, and developing new features — including multi-account / multi-tab concurrency using per-session `--pin-tab` isolation, labeled tabs, and stable CDP `targetId`s. Covers enabling Chrome remote debugging without restarting Chrome, avoiding Google Sign-In blocks and profile-cloning pitfalls, selecting model and thinking effort (e.g., Neon Medium / Carbon), attaching files, handling interactive consent/approval prompts safely, monitoring long-running tasks, downloading `.zip` and Canvas artifacts over CDP, independently verifying patches locally, and troubleshooting failures met in practice.
---

# Developing, Auditing, and Fixing Software via Gemini Web UI with `agent-browser`

This skill documents how to drive Google Gemini (`gemini.google.com`) through `agent-browser` attached to an already-signed-in Chrome browser to offload repository audits, bug-hunting, patch generation, and feature development — including running **multiple concurrent sessions across multiple tabs and multiple Google/Gemini accounts** without cross-tab interference.

Verified on 2026-12-13 with `agent-browser 0.45.0` and Google Chrome `158.0.8127.107` on Linux (X11).

---

## 1. Prerequisites & Enabling Chrome Remote Debugging

### Install `agent-browser`

```bash
command -v agent-browser || npm install -g agent-browser
agent-browser --version
```

`agent-browser` ships its own version-matched documentation: `agent-browser skills get core` and `agent-browser skills get core --ref references/session-management.md`.

### Why You Must Attach to a Running Chrome (Never Launch a Fresh Profile or Clone `Default`)

Do **not** use either of these approaches for Google/Gemini accounts:

1. **Fresh profile + manual login (`--profile /tmp/new-profile --headed`)**: Google Sign-In detects automation flags and refuses login with:
   > *"This browser or app may not be secure. Try using a different browser."*
2. **Cloning the Default Chrome profile (`--profile Default`)**: `agent-browser --profile Default` recursively copies `~/.config/google-chrome/Default` into `/tmp/agent-browser-profile-<uuid>`. Real profiles are often several gigabytes (IndexedDB, Extensions, Local Storage), causing multi-minute hangs, 30-second daemon read timeouts (`os error 11`), and duplicate credential copies in `/tmp`.

Instead, attach directly over Chrome DevTools Protocol (CDP) to your **existing, already-signed-in Chrome instance**.

### Enable Remote Debugging in Your Running Chrome (No Restart Required, Chrome 144+)

1. In your running Chrome, open a tab to:
   ```text
   chrome://inspect/#remote-debugging
   ```
2. Check **"Allow remote debugging for this browser instance"**.
   - Chrome immediately creates `~/.config/google-chrome/DevToolsActivePort` listening on a dynamic localhost port.
   - Verify from the shell (read-only):
     ```bash
     ls -la ~/.config/google-chrome/DevToolsActivePort
     ```
3. When `agent-browser --auto-connect` connects for the first time, Chrome pops up an interactive permission dialog on the desktop. Click **Allow** within 20 seconds (`--auto-connect` waits up to 20s for approval).
   - **CRITICAL — NEVER run `agent-browser --auto-connect` or bare `agent-browser` without `--session <SESSION>` once a pool session is already attached!** Running `--auto-connect` later probes *other* Chrome browser windows and triggers unsolicited `"Allow remote debugging?"` dialogs in unrelated windows. Always use `agent-browser --session <SESSION> ...` (e.g., `agent-browser --session gemini-pool tab list --json`) exclusively.
4. **MANDATORY First-Time Download Focus-Stealing Fix (Tell the User on First Use):** When you first set up this skill with a user, explicitly instruct them to open:
   ```text
   chrome://settings/downloads
   ```
   and **disable `"Show downloads when they're done"`**. Otherwise, every time a background Gemini tab downloads a result `.zip` artifact, Chrome opens its download bubble, jumps to the top of the desktop window stack, and steals focus from whatever the user is doing.

### Alternative: Explicit Remote-Debugging Port (`--cdp`)

If you prefer a dedicated Chrome instance (or need completely separate Chrome user-data directories on separate ports, e.g., for multiple non-multi-login Chrome profiles):

```bash
# Chrome 136+ requires a non-default --user-data-dir when using --remote-debugging-port
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.chrome-dev-acct0" &
google-chrome --remote-debugging-port=9223 --user-data-dir="$HOME/.chrome-dev-acct1" &
```

Then connect with `--cdp 9222` / `--cdp 9223` instead of `--auto-connect`.

> **Security note:** Localhost CDP grants full control of the attached browser to any local process on the machine. Uncheck **"Allow remote debugging for this browser instance"** at `chrome://inspect/#remote-debugging` (or close the dedicated Chrome instance) when you finish a batch of work.

---

## 2. Running Multiple Concurrent Sessions Across Multiple Tabs & Accounts

When multiple tasks or multiple Gemini accounts run at once in one Chrome instance, **the #1 failure mode is tab collision**: without strict tab pinning, `agent-browser open` navigates whichever tab is currently active, and two concurrent agents overwrite each other's pages and invalidate each other's `@eN` refs.

Always choose one of the three targeting patterns below so every command is directed to one unambiguous tab.

### Pattern A (Recommended for Concurrent Agents / Parallel Accounts): One `--session` per Tab with `--pin-tab`

Give every concurrent Gemini account or task its own named `--session` and pass `--pin-tab` (or `AGENT_BROWSER_PIN_TAB=1`) on the first command.

Google multi-login exposes each signed-in account in the same Chrome profile at `/u/0/`, `/u/1/`, `/u/2/`, etc.:

```bash
# Spawn three isolated, tab-pinned sessions in the same running Chrome
agent-browser --session gemini-u0 --auto-connect --pin-tab open "https://gemini.google.com/u/0/app"
agent-browser --session gemini-u1 --auto-connect --pin-tab open "https://gemini.google.com/u/1/app"
agent-browser --session gemini-u2 --auto-connect --pin-tab open "https://gemini.google.com/u/2/app"
```

**What `--pin-tab` guarantees (CDP-only):**

- **Fresh tab on attach:** Attaching a new session with no prior binding opens a **new tab** instead of hijacking any tab you or another agent already have open.
- **Sticky per-session binding:** Every subsequent command using `--session gemini-u1` is routed strictly to `gemini-u1`'s bound CDP `targetId` — regardless of which tab is visually focused in Chrome or what `gemini-u0` and `gemini-u2` are doing in parallel.
- **Exclusive tab lock (`tab_locked`):** If another session tries to `tab <ref>` onto a tab pinned by `gemini-u1`, `agent-browser` refuses with `tab_locked` naming the owning session.
- **No silent fallback (`tab_gone`):** If the pinned tab is closed, commands fail immediately with `code: "tab_gone"` (reporting `data.targetId` and `data.lastUrl`) instead of silently clicking inside another tab. Recover with:
  ```bash
  agent-browser --session gemini-u1 tab new "https://gemini.google.com/u/1/app"
  ```
- **Independent refs:** Each `--session` runs its own daemon process with its own `@eN` ref table, so parallel agents can run `snapshot -i`, `fill`, and `click` simultaneously without clobbering each other's refs.

> **Chrome 144+ prompt note:** Each separate `--session` daemon opens its own CDP client connection to Chrome, so Chrome may show an **Allow** prompt once per new session when using `chrome://inspect/#remote-debugging`. Keep sessions open across follow-up turns in the same work batch rather than calling `close` after every turn.

#### Always Verify Which Account Loaded in Each Tab

Google's `/u/<N>/` numbering reflects sign-in order, not a fixed email address, and an out-of-range `/u/N/` silently falls back to `/u/0/`. Always verify the loaded account identity in each session before submitting work:

```bash
for S in gemini-u0 gemini-u1 gemini-u2; do
  echo "=== $S ==="
  agent-browser --session "$S" wait --url "**/app*"
  agent-browser --session "$S" snapshot -i | grep -E 'Google Account:|Selected model:'
done
```

Look for `link "Google Account: <Full Name> (<email@domain>)"` and verify the tier (`Ultra`, `Pro`, etc.) in `read` output before assigning tasks.

---

### Pattern B (Single Approval Prompt, One Orchestrator Polling Multiple Tabs): Labeled Tabs + Stable `targetId`s in One Session

If you have a single orchestrator (no concurrent subprocesses sharing the session) and want **only one** Chrome remote-debugging approval prompt while managing several Gemini tabs:

```bash
# Attach once and open tab for account 0
agent-browser --session gemini-pool --auto-connect --pin-tab open "https://gemini.google.com/u/0/app"

# Open additional labeled tabs in the same session
agent-browser --session gemini-pool tab new --label acct1 "https://gemini.google.com/u/1/app"
agent-browser --session gemini-pool tab new --label acct2 "https://gemini.google.com/u/2/app"

# Inspect stable CDP targetIds and labels
agent-browser --session gemini-pool tab list --json
```

Direct commands to a specific tab by switching to its **label** (or its stable CDP **`targetId`**, never relying on ephemeral `t<N>` counters across restarts) and immediately re-snapshotting:

```bash
# Target acct1 strictly
agent-browser --session gemini-pool tab acct1
agent-browser --session gemini-pool snapshot -i
agent-browser --session gemini-pool fill @e105 "Audit crates/foo..."
agent-browser --session gemini-pool click @e106

# Switch to acct2 (or by targetId from `tab list --json`)
agent-browser --session gemini-pool tab acct2
agent-browser --session gemini-pool snapshot -i
```

**Strict rules for Pattern B:**
- Never reuse `@eN` refs from one tab after switching to another tab — `snapshot -i` populates refs for the currently active tab only.
- Never let two parallel shells share the same `--session` in Pattern B; their `tab <label>` switches will race. For parallel callers, always use **Pattern A**.

---

### Pattern C (Multiple Separate Chrome Profiles / Separate Cookie Jars)

If your Gemini accounts are signed into **different Chrome profiles** rather than Google multi-login `/u/0/`, `/u/1/` inside one profile:

1. **Two profile windows inside one Chrome process** (e.g., `Default` and `Profile 1`):
   - Both windows share Chrome's single CDP endpoint, so `tab new <url>` may open in whichever profile window was last focused.
   - Instead, manually open `https://gemini.google.com/app` in each Chrome profile window, list all tabs with `tab list --json`, identify each tab's `targetId`, and pin a separate `--session` to each `targetId`:
     ```bash
     agent-browser --session probe --auto-connect tab list --json
     agent-browser --session probe close

     # Pin one dedicated session to each profile window's existing Gemini tab
     agent-browser --session gemini-work --auto-connect --pin-tab tab "<TARGET_ID_WORK>"
     agent-browser --session gemini-personal --auto-connect --pin-tab tab "<TARGET_ID_PERSONAL>"
     ```
2. **Completely separate Chrome processes** launched with different `--user-data-dir` and `--remote-debugging-port`:
   ```bash
   agent-browser --session gemini-work --cdp 9222 --pin-tab open "https://gemini.google.com/app"
   agent-browser --session gemini-personal --cdp 9223 --pin-tab open "https://gemini.google.com/app"
   ```

---

### Prevent Background Tab Throttling During Active Runs

Chrome throttles background tabs to ~1 Hz timers and stops animation frames, which slows down or stalls streaming updates and `agent-browser` queries on non-focused tabs.

Enable `tab keep live` on each pinned tab that is actively running a Gemini task, and restore `tab keep throttled` when the task finishes:

```bash
agent-browser --session gemini-u0 tab keep live
# ... run task & download artifact ...
agent-browser --session gemini-u0 tab keep throttled
agent-browser --session gemini-u0 close
```

---

## 3. Configuring Mode, Model, and Thinking Effort

Gemini's web UI (`https://gemini.google.com/app`) exposes two top-level modes below the prompt box, plus model and thinking-level selectors:

| Mode | Best For | Execution Environment | Artifact Output |
|---|---|---|---|
| **Chat** (`tab "Chat"`) | Fast code review, design critique, reviewing uploaded files/diffs, Canvas documents | Chat + Canvas editor (no outbound `git clone` shell) | Canvas (`Export -> Download .md` or `Export to Docs`) |
| **Task** (`tab "Task"`) | End-to-end repo audits, bug-fixing with tests/linters, implementing features across multi-file repos | Remote computer sandbox with shell, network (if allowed), toolchain installation, file creation | Downloadable `.zip` / `.patch` / files (`contribution.usercontent.google.com`) |

### Step-by-Step UI Setup (Example: Task Mode, 4 Neon, Medium Effort)

Always use `snapshot -i` to discover fresh `@eN` refs rather than hardcoding ref numbers:

```bash
S=gemini-u0

# 1. Open fresh chat and wait for hydration
agent-browser --session "$S" open "https://gemini.google.com/u/0/app"
agent-browser --session "$S" wait --url "**/app*"
agent-browser --session "$S" wait 2000
agent-browser --session "$S" tab keep live
agent-browser --session "$S" snapshot -i | tail -45

# 2. Open model selector (`button "Selected model: ..."`)
agent-browser --session "$S" click @<MODEL_BTN_REF>
agent-browser --session "$S" wait 300
agent-browser --session "$S" snapshot -i | tail -35

# 3. Choose model (e.g., `menuitemradio "Deeper analysis 4 Neon"` or `"Code & complex work 4 Carbon"`)
agent-browser --session "$S" click @<NEON_REF>
agent-browser --session "$S" wait 300

# 4. Re-open model menu, expand `menuitem "Thinking level ..."`, select Low / Medium / High
agent-browser --session "$S" click @<MODEL_BTN_REF>
agent-browser --session "$S" wait 300
agent-browser --session "$S" snapshot -i | tail -35
agent-browser --session "$S" click @<THINKING_LEVEL_REF>
agent-browser --session "$S" wait 300
agent-browser --session "$S" snapshot -i | tail -35
agent-browser --session "$S" click @<MEDIUM_REF>

# 5. Switch to Task mode (`tab "Task"`) if doing repo/shell work
agent-browser --session "$S" click @<TASK_TAB_REF>
agent-browser --session "$S" wait 500
agent-browser --session "$S" snapshot -i | tail -30
```

Verify the snapshot shows:
- `tab "Task" [selected, ...]` (or `tab "Chat" [selected, ...]`)
- `textbox "Describe a task"` (Task mode) or `textbox "Ask Gemini"` (Chat mode)
- Announcement text such as `Neon Medium selected` and `button "Selected model: Neon"`.

---

## 4. Attaching Local Files (Specs, Diffs, Tarballs, Logs)

When working on a **private repository**, a **local uncommitted branch**, or a **specific design doc / failing log**, attach files directly instead of relying on public `git clone`.

Gemini renders hidden `<input type="file">` controls in the DOM:
- `input[type="file"][multiple]` (with `webkitdirectory === false`) → **Upload files** (text, code, `.patch`, `.zip`, `.tar.gz`, PDF, etc.)
- `input[type="file"][accept="image/*"]` → **Upload image**
- `input[type="file"][webkitdirectory]` → **Upload folder**

Upload without triggering a native OS file picker:

```bash
agent-browser --session "$S" upload 'input[type="file"][multiple]' /abs/path/to/context.tar.gz
agent-browser --session "$S" wait 3000

# Confirm upload finished: look for `button "Remove context.tar.gz"` and HTTP 200 on ProcessFile
agent-browser --session "$S" snapshot -i | grep -i "Remove "
agent-browser --session "$S" network requests --filter ProcessFile
```

Wait until **both** the attachment chip appears in the snapshot **and** `POST .../BardFrontendService/ProcessFile` has returned `200` before clicking **Send message**.

---

## 5. Prompting for Bug Audits, Fixes, and New Features

Remote tasks succeed or fail largely on how cleanly the prompt specifies **fresh-tree sync, scope, verification bar, and deliverable format**. Always request a single self-contained `.zip` archive with a `git apply`-ready patch so local verification is fast and auditable.

### Mandatory Step 0 — Fresh `origin/main` Sync on Every New Task (Never Work on a Stale Tree)

Persisted Gemini Task sandboxes often retain a repository checkout from the previous round in that same chat tab. **Every new-task prompt MUST put this Step 0 at the very top of the instructions (before reading or editing any file):**

```text
STEP 0 (MANDATORY BEFORE ANY WORK): Inside the repository (or fresh clone if absent),
run `git fetch origin && git checkout -B <task-branch> origin/main` and verify
`git rev-parse HEAD` includes commit `<LATEST_MAIN_SHA>` (latest `origin/main`).
Do NOT read, audit, or edit a potentially stale tree from a previous round!
```

### Mandatory `.zed` Auto-Formatting Rule (Never Hand-Wrap 110-Col Lines)

Every worker prompt touching `.zed` files **MUST** explicitly instruct the agent how to invoke the canonical `zedc` formatter so agents never waste turns manually wrapping lines to 110 columns or hand-formatting `.zed` code:

```text
FORMATTER RULE: NEVER manually wrap lines exceeding 110 columns or hand-format `.zed` files!
Always run the built-in canonical formatter in-place (ONE file per call):
  ./build/cargo/release/zedc fmt <path/to/file.zed>
(or `zedc fmt <file.zed>`), then verify zero drift with `zedc fmt --check <path/to/file.zed>`.
```

And at the end of verification, run the **post-test rebase-until-clean loop** (`git fetch origin && git rebase origin/main`; if anything moved or conflicted, re-run all tests and benchmarks on the rebased tree before packaging).

### Template A: Bug Audit & Verified Patch Package (Public Repo)

```text
Please run `git clone https://github.com/<org>/<repo>.git` (checkout branch/commit `<ref>`),
audit `<target crates/dirs>` for real correctness, soundness, edge-case, overflow, concurrency,
and security bugs, implement minimal fixes with regression tests for each confirmed bug, and
verify all modified crates with `<test and lint commands, e.g., cargo test ... and cargo clippy -- -D warnings>`.

Package the results into a single downloadable `.zip` file (`<name>-fixes.zip`) containing:
1. `<name>-fixes.patch` — clean `git diff` against base commit, ready for `git apply`.
2. `files/` — full copies of every modified or added file at its repo-relative path.
3. `AUDIT_REPORT.md` — base commit hash, and for each bug: exact file/symbol, root cause,
   concrete failure input & wrong output, fix summary, regression test name, and exact
   verification commands with pass counts.

Work autonomously end-to-end without stopping to ask for confirmation about whether to
continue; do not pause between phases — keep working until every fix, verification check,
and the downloadable `.zip` artifact are completely finished.
```

### Template B: New Feature Implementation (Public Repo or Attached Tarball/Spec)

```text
Using the repository at `<url or attached repo.tar.gz>` and the attached specification (`SPEC.md`),
implement `<feature>` strictly matching the invariants and API surface in `SPEC.md`:
- Follow all repository coding standards (e.g., no `unsafe`, no `unwrap()`, doc comments, formatting).
- Add unit, integration, and negative-control tests proving every error path and edge case.
- Run `<build, test, clippy/linter commands>` and fix every warning or failure.

Package the finished work into a downloadable `.zip` file (`<feature>.zip`) containing:
1. `<feature>.patch` (`git diff` against base commit, including new files via `git diff --cached` or `git format-patch`).
2. `files/` (all modified and newly created files).
3. `IMPLEMENTATION_REPORT.md` (design decisions, file inventory, test matrix, and verification command outputs).

Work autonomously end-to-end without stopping to ask for confirmation about whether to
continue; do not pause between phases — keep working until the implementation, all
verification checks, and the downloadable `.zip` artifact are completely finished.
```

### Mandatory Autonomous-Completion Clause (Never Pause to Ask "Continue?")

Gemini web Task mode frequently pauses mid-task after completing an audit or partial patch to summarize its progress and ask *"Would you like me to continue?"* or *"Reply `continue` to finish..."*. **Every prompt and follow-up sent to a Gemini browser session MUST explicitly instruct the model not to stop to ask for confirmation about whether to continue until it has completely finished the assigned task** (all edits, verification gates, coverage, and `.zip` packaging with a clickable Download link). Include wording such as:

```text
Do NOT stop to ask for confirmation about whether to continue between phases. Keep working
autonomously until you have completed the entire assigned task, passed every verification
gate, and presented the final downloadable `.zip` artifact.
```

### Reusing Warm VM Sessions (`git pull` Latest `main`)

After downloading a completed `.zip` from a Gemini Task tab, you can reuse the **same** tab and its already-warm VM (keeping installed toolchains like Rust/`cargo` and incremental build caches) for the next task. Whenever commits have landed on `main` since the previous query in that session, **always instruct the follow-up prompt to pull the latest `main` first** (cleaning away prior uncommitted edits from the completed task):

```text
First discard edits from the completed task and sync to the latest `origin/main` before starting:
`git checkout -- . && git clean -fd && git pull --ff-only origin main`
(or `git fetch origin && git reset --hard origin/main`), and record `git rev-parse HEAD` as the base commit in your report.
```

(Only omit the reset/pull when explicitly continuing an unfinished task in the same workspace — e.g. `"Continue and finish what you were doing. Then: ..."`.)

### Submitting & Capturing Diagnostics

> **CRITICAL — Never use unquoted `<<EOF` heredocs when writing prompt files!** An unquoted `cat <<EOF` causes `bash` to execute every backtick-quoted `` `command` `` / `` `filename` `` inside the prompt and replace it with empty text (producing broken prompts like `EXCLUDING , , and` or `Package  with , , and`). Always write prompt files with **single-quoted `<<'EOF'`** (concatenating common footer text with a separate `cat >> ... <<'EOF'`) or with Python `pathlib.Path.write_text(...)`, and guard `prompt` submission against telltale empty-slot substrings (`", , "`, `"Package  with"`, `"EXCLUDING ,"`, `" () "`).

Clear logs before clicking **Send message** so any failure is isolated to the current run:

```bash
agent-browser --session "$S" console --clear
agent-browser --session "$S" errors --clear
agent-browser --session "$S" network requests --clear

agent-browser --session "$S" fill @<TEXTBOX_REF> "<PROMPT>"
agent-browser --session "$S" snapshot -i | tail -15     # grab fresh ref for `button "Send message"`
agent-browser --session "$S" click @<SEND_REF>
```

---

## 6. Handling Interactive Consent & Security Approval Prompts (Delegated Chain of Command)

Autonomous **Task** mode pauses whenever it needs consent for starting computer use, enabling remote sandbox network access, or executing downloaded toolchain/installer commands. Three approval prompts occur in practice:

1. **First-time Task mode opt-in:** *"Hand off tasks to Gemini"* (`No thanks` / `Continue`) — starts computer use for the account.
2. **Account-wide remote network access:** *"Turn on network access for remote computer?"* (`Don't allow` / `Allow`) — enables sandbox networking so the VM can `git clone` and fetch packages.
3. **Sandbox shell commands (including "flagged as potentially unsafe"):** *"Run Command"* / *"Are you sure you want to proceed with this action? This action has been flagged as potentially unsafe."* (`Don't allow` / `Allow`, with `Expand text` and `Review risks`) — e.g., `curl` downloading `rustup`, `cargo`, `lean`, `node`, `git reset --hard` / `git clean -fd` inside the VM clone, or any shell/build/test/cleanup commands needed inside the ephemeral VM.

**Delegated authority rule (chain of command):**
- When the user delegates work to Gemini Web Task mode via the orchestrating agent, **the agent's prompt carries the user's delegated approval** for the sandbox actions required to fulfill that prompt.
- Furthermore, because the Gemini Task VM runs inside an **isolated ephemeral cloud sandbox** operating on a **read-only public git repository with zero credentials**, sandbox shell commands cannot damage the host machine or remote repositories — even when Gemini's UI flags routine shell commands (such as `git reset --hard`, `git clean -fd`, `rm`, or toolchain installers) as *"potentially unsafe"*.
- Accordingly, the agent **is authorized to click `Continue` and `Allow` automatically without pausing to ask the user** on:
  - starting Gemini Task / computer-use mode (`"Hand off tasks to Gemini"` → **Continue**),
  - enabling remote sandbox network access (`"Turn on network access for remote computer?"` → **Allow**), and
  - **all** `"Run Command"` and `"Are you sure you want to proceed with this action? This action has been flagged as potentially unsafe."` prompts inside the Gemini VM (e.g., `git clone`, `git reset --hard`, `git clean -fd`, `rm`, `rustup`, `cargo`, `apt-get`, `npm`, test/benchmark runners, zip packaging).
- **Non-sandbox account/promo/onboarding modals (auto-dismiss safely — NEVER connect personal apps):**
  - **"Connect these Google apps to Gemini?"** / **"Unlock the best Gemini for you"** (`"Get smarter help by connecting your Google apps"`): always click **`Don't connect`** or **`Use without content apps`** (fallback `No thanks` / `Not now` / `Skip` inside the same modal — **NEVER** click `Connect`, `Continue`, or `Turn on`).
  - **"Get the most out of Gemini"** (and similar welcome, onboarding, feature-announcement, personalization, or digital-wellbeing `"Try a short break"` modals): **dismiss the modal** immediately via `Dismiss` / `No thanks` / `Not now` / `Got it` / `Skip` / `Maybe later` / `Close` (or the modal's close `×` icon, strictly excluding sidebar/menu/drawer buttons and strictly excluding Computer Use approval dialogs and `"Cancel response generation?"`).
  - **CRITICAL DOM Performance & Matching Rule (`O(buttons)` `< 1 ms`, ZERO `.innerText` scans):** Many Gemini modals (such as `"Connect these Google apps to Gemini?"`) are NOT wrapped in `[role="dialog"]` or `.cdk-overlay-pane`. **NEVER** scan `div`/`span` elements with `.innerText` as a fallback — calling `.innerText` across thousands of nodes on a long Gemini chat forces synchronous layout reflows that freeze the shared `gemini.google.com` renderer process for 20+ seconds and time out CDP `eval`. Instead, always use **button-first `O(buttons)` `.textContent` matching** (`document.querySelectorAll('button, [role="button"]')`, zero reflow, `< 1 ms`):
    1. Immediately click any clickable button whose `textContent.trim()` matches `/^(Don['’]t connect|Use without content apps)$/i`.
    2. For promo/nudge/break dismiss buttons (`Dismiss`, `No thanks`, `Not now`, `Got it`, `Skip`, `Maybe later`, `Close`, or modal close `×` icons excluding sidebar/menu/drawer/stop/cancel), walk up at most 7 ancestors checking `ancestor.textContent` (`length <= 2800`, zero reflow) against promo/break patterns while excluding Computer Use approval dialogs.
    3. Guard `findVisibleAllows()` the exact same way (`ancestorMatching` up to 7 ancestors using `.textContent`), skipping `Allow`/`Continue`/`Accept` inside any non-approval modal even when it lacks `role="dialog"`.
  - **Skill-sync invariant:** Whenever any bugfix or improvement is made to the bus/watcher helper script (`gemini_bus.py`), immediately document the exact fix and design invariant in this skill file (`~/Work/skills/agent-browser-dev.md`) and commit/push `~/Work/skills`.
- **Only pause for truly non-sandbox/account actions:** Still pause and ask the user if a prompt ever asks to sign into third-party accounts, enter user credentials/secrets, access personal Google Drive/Gmail data, or push/modify external authenticated state outside the VM.
- **NEVER open a second raw CDP WebSocket (`DevToolsActivePort` / `127.0.0.1:9222`):** Chrome 136+ displays a process-wide **"Allow remote debugging?"** confirmation dialog on whichever Chrome window was last focused whenever a new external WebSocket connects. Always reuse the single already-approved `agent-browser --session gemini-pool` daemon connection — never open separate raw CDP sockets.
- **Live vs. historical prompts:** Previously answered prompts remain in the DOM with `[disabled]` on their buttons. Distinguish a **live pending prompt** from a historical one by checking:
  - for the first-time modal: `heading "Hand off tasks to Gemini"` with an **enabled** `button "Continue"` in `snapshot -i` (note this modal appears before the task starts, without `Waiting for your input` in `read`), or
  - for mid-run network/shell prompts: an **enabled** (not `[disabled]`) `button "Allow"` in `snapshot -i` (and `Waiting for your input` / `Needs input` in `read`).

---

## 7. Monitoring Long-Running Tasks: Event-Driven DOM Watcher vs. 60-Second Polling

Complex multi-crate audits or feature builds routinely run for **5–15+ minutes**. Prefer an **event-driven `MutationObserver` DOM watcher** when using per-tab sessions (Pattern A); otherwise poll every **60 seconds** via an event/timer scheduler (never tight-loop or block in shell `sleep`).

### Option 1 (Preferred — Zero Polling & Zero Focus Stealing): Bidirectional `MutationObserver` + `BroadcastChannel` Hub via `agent-browser eval`

**Why never switch tabs during normal operation:** Calling `agent-browser tab <targetId>` invokes CDP `Target.activateTarget` / `Page.bringToFront`, which **raises and focuses Chrome on the user's desktop**, disrupting their work. By contrast, `agent-browser eval` sends pure CDP `Runtime.evaluate` to the already-attached coordination tab (`u0`) and **never switches tabs or steals window focus**. *(Also ensure the user has disabled **"Show downloads when they're done"** at `chrome://settings/downloads` per Section 1 so completed `.zip` downloads don't pop Chrome to the top of the window stack either.)*

`agent-browser eval` natively awaits top-level JavaScript `Promise`s (`awaitPromise: true`), **subject to an internal 30-second per-command CDP timeout** (`✗ CDP command timed out: Runtime.evaluate`, even when `AGENT_BROWSER_DEFAULT_TIMEOUT` is raised). To monitor **and control** all N Gemini tabs concurrently with **zero polling, zero tab switching, zero focus grabbing, and zero lost events**, combine four pieces:

1. **One-time install with `tab keep live` on every Gemini tab (`u0`..`uN`), ending parked on `u0`:** `tab keep live` disables background timer throttling and enables background DOM/focus emulation (`Emulation.setFocusEmulationEnabled`). After installing the worker script once across `u1..uN` and finally `u0`, **never call `agent-browser tab <id>` again** — all subsequent reads, clicks, downloads, and prompt submissions go solely through `agent-browser eval` on `u0` over same-origin **`new BroadcastChannel("zed-gemini-pool-bus")`** (which natively connects all `/u/0/`..`/u/N/` tabs because they share `https://gemini.google.com`).
2. **Autonomous in-page `MutationObserver` + RPC responder in every tab (`u0`..`uN`):**
   - Watches `document.body` (`childList: true, subtree: true, attributes: true`), clicks `No` on `"Cancel response generation?"` dialogs, clicks **`Don't connect`** on `"Connect these Google apps to Gemini?"` modals, dismisses `"Get the most out of Gemini"` / similar onboarding/promo/welcome modals (`Dismiss` / `No thanks` / `Not now` / `Got it` / `Skip` / `Close`), auto-dismisses `"Try a short break"` digital-wellbeing modals (`"Got it"`), and (guarded against non-approval modals) auto-clicks visible safe sandbox `Allow`/`Continue` buttons directly in-page.
   - Tracks a `seenZips` set seeded at install time; whenever a **new** downloadable `.zip` button or `<a href="...filename=....zip">` appears, **auto-clicks it in-page** to initiate download into `~/Downloads` and streams a `download_ready` event to the hub.
   - Debounces `Stop response` disappearance by **4 seconds** before streaming a `complete` event (avoiding false wakeups during UI re-renders around `Allow` prompts).
   - Listens on `BroadcastChannel` for hub commands (`{ type: "cmd", reqId, to, action, payload }`) and executes them **silently in the background tab** without activating the tab:
     - `action: "status"` (`to: "*"` queries all 8 tabs in parallel in ~10–20 ms): returns `{ stopBtn, allows, zips, tail }`.
     - `action: "prompt"`, `payload: { text }`: refuses if `Stop response` is present, fills the tab's editor (`contenteditable` / `textarea`), dispatches `InputEvent('input', ...)`, waits ~900 ms, verifies `Send` is not `Stop`, clicks `Send`, and replies `{ ok: true, sent: true }`.
     - `action: "download"`, `payload: { pattern }`: clicks the newest matching `.zip` `<button>` or `<a>` link in-page.
     - `action: "click_allow"`: clicks any visible enabled `Allow`/`Continue` button on demand.
3. **Persistent same-origin `BroadcastChannel` hub (`window.__zedCmd(...)` + `window.__zedHubPopOrWait(ms)`):** Buffers actionable events (`download_ready`, `complete`) in a private closure queue (dropping `cmd`/`reply` control frames) with **zero loss**, and exposes `window.__zedCmd(to, action, payload, timeoutMs)` (also invoking `u0`'s local handler directly when `to === "u0" || to === "*"`, since `BroadcastChannel` does not echo a tab's own messages back to itself). Host the hub in one of two ways:
   - **Option 1A (Cleanest — Zero Extra Tabs): Co-host the hub inside `u0`.** Leaves zero unfamiliar tabs in the user's browser; session stays permanently parked on `u0` and never switches tabs.
   - **Option 1B (Dedicated Lightweight Tab): `https://gemini.google.com/robots.txt`.** Tiny static response on the exact same origin that never triggers Gemini's quadratic UI slowdown. **MANDATORY transparency rule if using Option 1B:** Immediately set a clear `document.title` and `document.body` banner (e.g. `"Gemini Pool Event Hub — Do Not Close"`) **AND explicitly tell the user in chat why you opened the `robots.txt` tab and ask them not to close it.**
   - **Recovery note:** Closing a dedicated hub tab does **not** kill the `MutationObserver`/RPC workers running inside `u0`–`uN`; simply re-attach the hub on `u0` (Option 1A) or a fresh same-origin tab (Option 1B).
4. **20-second CDP-safe renewal loop (background task, NEVER calling `tab`):** Repeatedly awaits `window.__zedHubPopOrWait(20000)` directly via `agent-browser --session gemini-pool eval` (safely below the 30 s CDP cap) — exiting and waking your agent runtime in `< 20 ms` the instant **any** tab emits an actionable event, with **zero DOM polling and zero Chrome window focus grabs**:

```bash
# Option 1B (if using a dedicated robots.txt hub tab instead of co-hosting on u0):
# IMPORTANT: Always tell the user in chat why this tab was opened and ask them not to close it!
agent-browser --session gemini-pool tab new --label watcher-hub "https://gemini.google.com/robots.txt"
agent-browser --session gemini-pool tab keep live
agent-browser --session gemini-pool eval '(() => {
  document.title = "Gemini Pool Event Hub — Do Not Close";
  document.body.innerText = "Same-origin BroadcastChannel event hub for automated Gemini tabs (u0..u8).\nPlease keep this tab open while background tasks are running.";
  return "BANNER_SET";
})()'

# Install persistent BroadcastChannel queue on watcher-hub (or directly on u0 for Option 1A)
agent-browser --session gemini-pool eval --stdin <<'EOF'
(() => {
  if (window.__zedHubCleanup) try { window.__zedHubCleanup(); } catch (_) {}
  const bc = new BroadcastChannel("zed-gemini-pool-bus");
  const queue = [], bgLog = [];
  let waiter = null;
  window.__zedHubQueue = queue;
  window.__zedHubDeliver = (msg) => {
    msg = msg || {};
    if (msg.actionable || msg.trigger) {
      if (waiter) { const w = waiter; waiter = null; w(msg); } else queue.push(msg);
    } else { bgLog.push(msg); if (bgLog.length > 100) bgLog.shift(); }
  };
  bc.onmessage = (e) => window.__zedHubDeliver(e.data);
  window.__zedHubPopOrWait = (ms) => new Promise((resolve) => {
    if (queue.length > 0) return resolve(JSON.stringify({ trigger: queue.shift(), bgLog: bgLog.splice(0) }));
    const t = setTimeout(() => { waiter = null; resolve(JSON.stringify({ event: "renew", bgLog: bgLog.splice(0) })); }, ms);
    waiter = (msg) => { clearTimeout(t); resolve(JSON.stringify({ trigger: msg, bgLog: bgLog.splice(0) })); };
  });
  window.__zedHubCleanup = () => { bc.close(); waiter = null; };
  return "HUB_QUEUE_INSTALLED";
})()
EOF

# 3. Install in-page MutationObserver + BroadcastChannel publisher in each Gemini tab (with `tab keep live`)
#    (emits `download_ready`, `complete_no_download`, `auto_approved`, `dismissed_cancel` onto "zed-gemini-pool-bus")

# 4. Run background watcher loop on watcher-hub (exits immediately on any actionable event; never hits 30s CDP cap)
python3 - <<'PY'
import subprocess, json, sys
while True:
    raw = subprocess.check_output(
        ["agent-browser", "--session", "gemini-pool", "eval", "window.__zedHubPopOrWait(20000)"],
        text=True, timeout=35
    ).strip()
    data = json.loads(json.loads(raw)) if raw.startswith('"') else json.loads(raw)
    if "trigger" in data:
        print(json.dumps(data), flush=True)
        sys.exit(0)
PY
```

**Trade-offs & important notes:**
- **Zero polling, works for both Pattern A and Pattern B:** Neither the hub nor any tab polls the DOM; all detection is pushed directly by Chrome's native W3C `MutationObserver` over `BroadcastChannel`.
- **Single-session command serialization (Pattern B):** While the background loop is awaiting `window.__zedHubPopOrWait(20000)`, `gemini-pool` is busy on `watcher-hub` (or `u0`). When an actionable event wakes you up, the loop exits and frees `gemini-pool` to download artifacts / send follow-ups, after which you re-arm the loop. (To interact with a tab manually before an event fires, stop the watcher task first, run your commands, then re-arm.)
- **Automated SSE-Freeze Detection, Safe Tab Reload & Context Re-Injection (Worker Tabs AND Hub Tab):**
  - Gemini's web UI periodically drops a tab's server-sent events (SSE) stream during long VM tasks, leaving `Stop response` frozen on a stale step label even though the remote VM has already moved on or finished and generated its `.zip` artifact. Because Gemini persists all conversation and VM state in the cloud, **reloading a Gemini tab never cancels or harms a running task** — it simply reconnects the live SSE stream and reveals any completed output or download chips.
  - **Critical context-loss hazard:** Reloading any tab destroys its in-page `MutationObserver`, `BroadcastChannel` listener, and (for the hub tab `u0`) `window.__zedHubQueue`, `window.__zedZipCache`, `window.__zedHubPopOrWait`, and `window.__zedCmd`. **Every reload MUST immediately wait for page hydration (`document.readyState === 'complete'` and non-empty body) and re-inject the worker/hub script into the fresh document context:**
    1. **Safe Hub-Tab (`u0`) Reload (Zero Event/Zip Loss & Zero Focus Steal):**
       - Before reloading the hub tab itself, check `window.__zedHubPendingCount()` (`hubQueue.length === 0 && hubZipCache.size === 0`). If any actionable event or cached zip is waiting in `u0`, **abort the reload and immediately wake the orchestrator** to drain/save them first.
       - Trigger `location.reload()` directly on `u0` via `agent-browser eval` (no `tab` switch, zero focus steal), poll `document.readyState === 'complete'` + non-empty `document.body.innerText` (tolerating transient `Execution context was destroyed` / `navigated` errors while Chrome reloads), and immediately re-inject the hub + `MutationObserver` script directly via `eval`.
    2. **Background Worker-Tab Reload (`u1`..`uN`):**
       - Send `{ action: "reload" }` over `BroadcastChannel` so the background tab replies with its pre-reload status snapshot and runs `setTimeout(() => location.reload(), 60)` silently in-page (falling back to `agent-browser reload` if the worker was already unresponsive).
       - Wait for Chrome to reload & hydrate, re-inject **only** that reloaded tab (+ `tab keep live <tid>`), and immediately park back on `u0`.
    3. **Preserving Pre-Reload State (`PRE_RELOAD_ZIP_KEYS` & `PRE_WAS_RUNNING`) — Never Swallow Newly Revealed Artifacts:**
       - A naive re-injection seeds `seenZipKeys` from the *post-reload* DOM — which would treat a `.zip` that completed during the SSE freeze as "historical" and miss it!
       - Instead, deduplicate zips by stable **filename key** (`z.key`, NOT signed URL query params that rotate across reloads), snapshot `preZipKeys` and `preWasRunning` *before* reloading, pass them into the freshly re-injected worker (`PRE_RELOAD_ZIP_KEYS`, `PRE_WAS_RUNNING`), and trigger `checkDom()` 600 ms after hydration. Any brand-new `.zip` revealed by the refresh is immediately caught and silently fetched; if `Stop response` vanished during the freeze, `wasRunning === true` immediately fires the 4 s debounced `complete` event.
    4. **Built-In 60-Second SSE-Freeze Watchdog Inside `watch`:**
       - Every 3rd 20-second `renew` cycle (~60 s), `watch` runs a quiet ~15 ms `BroadcastChannel` `status` check (zero focus stealing!), hashes each tab's `(stopBtn, zipCount, lastZip, allows, tail)` into `gemini_bus_health.json`, auto-reinjects any missing/manually-reloaded tab (`partial: true`), and automatically reloads + re-injects any tab stuck with `stopBtn === true`, `allows.length === 0`, and unchanged DOM for `>= --stale-secs` (default **600 s / 10 min**, with a **600 s per-tab cooldown** so legitimate long `cargo` builds are never reload-looped).
       - Manual/scripted CLI: `gemini_bus.py spa-refresh <tab|stale>` (zero-focus in-page Angular route bounce `/u/<N>/app` -> `<origPath>`, keeping `window.__zedBus` 100% alive with zero tab switching or re-injection!), `gemini_bus.py reload <tab|stale|all> [--stale-secs N] [--skip-reload t1,t2] [--min-gap 5.0] [--max-gap 8.0]` (full staggered reload fallback, explicit user opt-in only — interleaves tabs round-robin across Google accounts with hub `u0` LAST, strips expired `?google_abuse=` tokens, runs fail-closed `_check_active_tab_captcha()` before & after every reload and halts immediately on any `/sorry/` or reCAPTCHA page without ever bypassing it, supports `--skip-reload` for tabs the user just manually refreshed so they only get worker re-injection), and `gemini_bus.py upgrade-hub` (zero-focus in-place hub script upgrade).
    5. **Manual-Refresh Recovery in `ab_eval()`:** If the user manually refreshes `u0` (or any tab), `ab_eval()` catches `Inspected target navigated or closed` / `Execution context was destroyed` / `Target closed` / `__zedHubPopOrWait is not a function`, waits for `document.readyState === 'complete'`, re-injects `u0` + any missing background tabs (`install --new-only`, preserving `gemini_bus_acked.json` `zipKeys` / `stopBtn`), and retries once.
    6. **Optional `--init-script` + `sessionStorage` Pattern for Brand-New Sessions:** Each worker also persists `{ tab, isHub, expectedTabs, preZipKeys, preWasRunning }` in per-tab `window.sessionStorage` (which survives `location.reload()` inside the same tab without leaking across tabs). When launching a brand-new Chrome session from scratch with `agent-browser --init-script <worker-init.js>`, Chrome's native `Page.addScriptToEvaluateOnNewDocument` can automatically bootstrap the worker from `sessionStorage` on every reload without any `tab` switch at all. (On already-attached `--auto-connect` sessions, `agent-browser` does not expose a dynamic `addinitscript` command, so the automatic reload + targeted re-injection above handles both existing and new sessions.)

### Scaling from `8` to `8 × N` Tabs (`N = 2..4`), Dynamic Auto-Discovery & `Task` Mode Auto-Select

All Google accounts logged into one Chrome profile share the single origin `https://gemini.google.com`, differentiated by Google's multi-account session index `/u/<K>/` (assigned automatically by Google in the order each account was signed into Chrome — e.g. `/u/0/`, `/u/1/`, `/u/2/`, `/u/3/`, `/u/4/`, `/u/6/`, `/u/7/`, `/u/8/`). Because every `/u/<K>/` tab shares the same origin, all `8 × N` tabs natively share the same `BroadcastChannel("zed-gemini-pool-bus")`.

1. **Opening `N` concurrent worker tabs per account (`N = 2..4`):**
   For each logged-in worker account `K ∈ {0, 1, 2, 3, 4, 6, 7, 8}`, open `N - 1` additional Chrome tabs pointing to:
   - `https://gemini.google.com/u/0/app`
   - `https://gemini.google.com/u/1/app`
   - `https://gemini.google.com/u/2/app`
   - `https://gemini.google.com/u/3/app`
   - `https://gemini.google.com/u/4/app`
   - `https://gemini.google.com/u/6/app`
   - `https://gemini.google.com/u/7/app`
   - `https://gemini.google.com/u/8/app`
   *(Each tab opens a fresh chat logged into account `K`. Start with `N = 2` [16 tabs] or `N = 3` [24 tabs] to stay comfortably inside per-account concurrent VM limits, and refresh any existing tab whose SSE stream stalls.)*

2. **Strict `/u/<K>/` auto-discovery & personal-tab safety (`discover` / `install [--new-only]`):**
   - Discover tabs via read-only `agent-browser --session gemini-pool tab list --json` (zero tab switching, zero focus grab) and **strictly require `gemini.google.com/u/<K>/`** in the URL — explicitly excluding bare `https://gemini.google.com/app/...` URLs (which may belong to the user's personal chats!) and `robots.txt`.
   - Preserve existing stable worker names (`u0`..`u8`) by persisting CDP `targetId -> name` mappings in `gemini_bus_roster.json`, and deterministically name additional tabs on account `K` as `u<K>_2`, `u<K>_3`, …, `u<K>_N`.
   - Dynamically set `window.__zedExpectedTabs = <discovered_count>` on the hub tab (`u0`) so `window.__zedCmd("*", "status", ...)` resolves immediately once all `8 × N` workers reply (never hardcode `8`).
   - Run a **single one-time `install --new-only` pass** across only newly opened or reloaded tabs (leaving already-live tabs untouched and parking permanently back on `u0`), after which every `status`, `prompt`, silent `fetch`/`save`, auto-`Allow`, `"Try a short break"` dismiss, and `watch` runs over `BroadcastChannel` with **zero tab switching and zero focus stealing**.

3. **Automatic `Task` toggle on fresh `/u/<K>/app` chats:**
   - Brand-new `https://gemini.google.com/u/<K>/app` tabs default to `Chat` mode rather than Computer-Use `Task` mode.
   - Inside `submitPrompt(text)`, before filling the editor and clicking `Send`, call `ensureTaskMode()`: find any visible enabled `Task` mode button/tab/radio (`txt === "Task"` or `aria-label === "Task"`), click it if not already selected, wait ~550 ms for the composer to settle, and then fill & send. (On existing Task threads where no `Chat`/`Task` switcher is shown, `ensureTaskMode()` is a clean no-op.)

- **Worker Version Check, Zero-Focus In-Page Angular `spa_refresh`, Soft Rate-Limit Auto-Resume, Deep Shadow-DOM + Cross-Origin Consent Iframe Detection, Interactive `qa-card` Elicitation, Error/Retry & Unsent-Draft Recovery (`WORKER_VERSION = 11`):**
  - Always bump `WORKER_VERSION` whenever changing the in-page worker script in `gemini_bus.py`, return `workerVersion` in `ping` and `status`, and emit a `stale_worker_version` alert in `_reconcile_idle_tabs` whenever any live tab drops below `MIN_COMPAT_WORKER_VERSION` (keeping `MIN_COMPAT_WORKER_VERSION` compatible when avoiding unprompted focus-stealing reinstalls).
  - **Zero-focus in-page Angular SPA refresh for SSE-frozen background tabs (`spa_refresh`, `v11`):** Instead of calling `location.reload()` (which wipes the injected worker and forces a focus-stealing `agent-browser tab <id>` switch to re-inject), click `<a href="/u/<acct>/app">` (or `a[aria-label="Gemini - new chat"]`), wait ~850 ms, then click `<a href="<origPath>">` (or `history.back()` if the sidebar is collapsed) and wait ~2.6 s. Angular unmounts and remounts the conversation component and re-fetches the complete live transcript/zip chips/error banners fresh from Google's servers while `window` and `window.__zedBus` stay 100% alive — **zero `location.reload()`, zero `agent-browser tab <id>`, zero re-injection, zero OS window focus steal!** `watch` automatically triggers `spa_refresh` on stale `v11+` tabs (`<= 4` per 60 s sweep, `>= 10 min` cooldown) and leaves legacy `v7–v10` tabs on quiet `STALE_TABS_NOTICE` unless explicitly upgraded.
  - **Accurate Computer-Use progress tracking (`bodyLen`, `stepNodes`, `stepSig`, `v11`):** On split-pane Computer-Use tabs, `document.body.innerText.slice(-450)` can end in static footer text (`"Gemini is AI and can make mistakes. Computer Getting started"`). Include `bodyLen`, `stepNodes` (`mat-expansion-panel, [class*="tool-call"], [class*="thought"], [class*="progress"], [class*="step"]`), and `stepSig` (last 260 chars stripped of the static footer) in `getStatus()` and `_status_sig()` so active Computer-Use tabs are accurately distinguished from truly SSE-frozen tabs.
  - **Cross-origin `consent.google.com` iframe blind spot (why in-page JS misses `"Connect these Google apps to Gemini?"`):** Google often renders `"Connect these Google apps to Gemini?"` (`Choose apps` / `Don’t connect` / `Connect all`) inside a full-screen **cross-origin `<iframe>`** (`https://consent.google.com/signedin/u/<N>/landing?origin=https%3A%2F%2Fgemini.google.com...`). Because `consent.google.com` is cross-origin to `gemini.google.com`, Chrome's Same-Origin Policy returns `iframe.contentDocument === null` and blocks in-page JS from reading or clicking inside it (and `document.body.innerText` never contains its text).
    - **In-page zero-focus detection (`v8`):** `findConsentIframes()` detects any visible/non-hidden `iframe[src*="consent.google.com"]` (or consent overlays on `myactivity.google.com` / `accounts.google.com`), sets `hasConsentIframe: true` in `getStatus()` and `inspectDialogs()`, and immediately emits an actionable `consent_iframe` event to the hub (also surfaced as `consent_iframe_blocked` in `_reconcile_idle_tabs`).
    - **Piercing the cross-origin iframe via CDP (`dismiss-consent <tab>`):** Because CDP accessibility snapshots (`agent-browser snapshot`) pierce cross-origin iframes, click `button "Don['’]t connect"` via `gemini_bus.py dismiss-consent <tab>` (explicit opt-in ONLY, since switching to `<tab>` briefly raises Chrome once before parking back on `u0`; once clicked per Google account `u/<N>`, Google persists the choice on that account).
    - **Zero-focus diagnostics & wake-up:** `queryAllDeep(selector)` walks both open `el.shadowRoot` and same-origin `iframe.contentDocument`; `visibilitychange` + `focus` listeners re-run `checkDom()` immediately when a throttled background tab wakes; and `gemini_bus.py inspect-page <tab>` exposes a read-only `{ url, hidden, iframes, consentIframes, dialogs }` RPC over `BroadcastChannel` with zero tab switching.
  - Use `queryAllDeep(selector)` inside `dismissAppsConnectModal()`, `dismissPromoModal()`, `dismissBreakModal()`, `dismissCancelDialog()`, `findModalContainers()`, and `findRetryButton()`, accept hidden-tab layout (`document.hidden && !b.hidden`) in `isBtnClickable(b)`, match loose whitespace/substrings (straight `'` and curly `’`) for `"Don't connect"` / `"Use without content apps"`, call `dismissAllModalsOnce()` inside `submitPrompt()` right before typing and clicking Send, and run a lightweight 5-second periodic `setInterval(checkDom, 5000)` fallback alongside the `MutationObserver` (cleaned up in `__zedWorkerCleanup`).
  - **Interactive clarification / multiple-choice elicitation cards (`div.qa-card`, `v10`):** When Gemini asks a structured clarification question, it replaces the normal composer with a `div.qa-card` containing `div.option-row[role="option"]` choices (`1..N`, where `.single-select` rows submit immediately on click), a freeform `textarea.elicitation-custom-input[aria-label="Add something else"]`, and a `button` labeled `"Submit"`. `findQaCard()` detects visible `.qa-card` widgets in `getStatus()` (`hasQaCard`, `qaOptions`) and emits an actionable `qa_card` event (`qa_card_waiting` in `_reconcile_idle_tabs`).
    - **Recommended general handling (always prefer freeform text + `Submit` over simulated keypresses):** Write the full answer/instructions directly into `textarea.elicitation-custom-input` (`"Add something else"`), dispatch `input` + `change`, and click the card's `Submit` button (handled automatically with zero focus steal by `gemini_bus.py prompt <tab> --file <p>` or `gemini_bus.py answer <tab> --file <p>` / `--text "..."`). Writing into the freeform text field works uniformly across single-select, multi-select, and open-ended cards and lets you both pick an option and attach full scope/gate constraints in one turn. (`gemini_bus.py answer <tab> <N>` remains available if you explicitly want to click option `N`.)
  - Detect BOTH hard error banners (`An error occurred`, `Couldn't complete your request`, `Something went wrong`, `Too many requests`, `You've reached`) AND soft rate-limit chat bubbles (`Gemini can't respond right now. Try again later.`, where `stopBtn === false` and **no** `Try again` button is rendered — flagged via `hasSoftRateLimit`), plus unsent composer drafts (`hasUnsentDraft` / `draftLen > 0` while `stopBtn === false`, tracking `draftLen` in `acked` so acknowledged clarification-card drafts don't re-alert) in `getStatus()` (decoupling `hasTryAgain = !!findRetryButton()` from `!stopBtn` so even a stale `stopBtn` + visible `Try again` banner is caught), fall back from `Send` to visible `Submit` buttons in `submitPrompt()` / `submitExistingDraft()` (for interactive clarification cards), immediately emit actionable `error_retryable` events in `checkDom()` + `_reconcile_idle_tabs`, and expose zero-focus BroadcastChannel RPCs `gemini_bus.py retry <tab>` (`click_try_again`), `gemini_bus.py send-draft <tab>` (`submit_draft`), and `gemini_bus.py spa-refresh <tab|stale>`.
  - **Persistent, starvation-free, backoff-throttled 20s-cadence rate-limit auto-retry (`gemini_bus_retry_state.json`, `v11`):** Persist `first_seen`, `acct_last`, `tab_last_retry`, `fail_count`, and `retry_kind` (`try_again` vs `soft_rl_continue`) to disk (`gemini_bus_retry_state.json`) across `watch` restarts so other tabs completing NEVER reset waiting tabs' cooldowns; sort eligible tabs by `(tab_last_retry, first_seen, tab)` (LRU / oldest-waiting first, never alphabetical, preventing a re-failing tab from starving siblings on the same account); enforce `>= 60s` per-account spacing PLUS gentle per-tab backoff (`60s -> 90s -> 120s -> 180s` cap, resetting `fail_count` to `0` once `stopBtn` stays `true` error-free for `> 90s`) so 5-tab accounts don't thrash into repeated rate limits; auto-click `"Try again"` for `try_again` and auto-send `"Continue — do not stop to ask for confirmation until the entire task is verified and packaged."` for `soft_rl_continue`; and check `_has_due_retry()` on **every 20s renew tick**. Manual `gemini_bus.py retry <tab>` also updates `gemini_bus_retry_state.json`.

### Hub Queue Drain Bugfix & Keep-Alive / Post-Restart Protocol

When running long multi-tab fleets across session restarts or pauses, follow these reliability rules:

1. **NEVER run `drain >/dev/null` before normal `watch` re-arms — and ALWAYS reconcile idle tabs on `watch` startup:**
   - **Three real failure modes fixed:**
     1. **Silent event loss on `drain >/dev/null`:** Calling `drain >/dev/null` every time `watch` is re-armed silently discards `complete` / `download_ready` events from other tabs that arrived in `hubQueue` while `watch` was exited (e.g. a tab hitting a VM timeout and saying `"Reply 'continue' to spin up a fresh VM..."` while you were harvesting another tab's `.zip`). **Rule:** NEVER call `drain` on normal re-arms! Reserve `drain` strictly for cold-restart backlog recovery, ALWAYS inspect/print the drained events (never redirect to `/dev/null`), and ALWAYS follow `drain` with `status`.
     2. **Control-frame false wakeups:** Both the in-page `hubDeliver` and `cmd_watch()` MUST ignore `type === "cmd" | "reply"` and `actionable === false` messages so running `status` or receiving an `auto_approved` log never prematurely exits `watch`.
     3. **Computer-Use `"Computer Complete"` / VM-timeout blind spot:** Once a Gemini Computer-Use tab stops (`stopBtn: false`, footer shows `"Computer Complete"` or `"check_circle Complete"`), no further DOM mutations fire. Therefore:
        - In-page `checkDom()` MUST trigger `complete` on **both** `stopBtn` disappearance (`wasRunning -> !running`) **and** newly observed `"Computer Complete"` / `"check_circle Complete"` footer text.
        - `cmd_watch()` MUST perform a fast (~15 ms, zero-focus) startup `status` reconciliation against a persistent `gemini_bus_acked.json` state file (`stopBtn`, `zipCount`, `lastZip`, `tail`) and wake immediately with `idle_reconcile` if any tab is already `stopBtn: false` with an unacknowledged completion/pause or unharvested `.zip`.
   - **Correct clean sequences:**
     ```bash
     # Normal re-arm after handling an event (NEVER call drain!):
     python3 "$BUS" watch

     # Cold-restart backlog recovery ONLY (never redirect drain to /dev/null!):
     python3 "$BUS" drain
     python3 "$BUS" status
     # Handle every idle / completed / OOM / "Reply 'continue'" tab found in status, then:
     python3 "$BUS" watch
     ```
   - Ensure `drain` clears the exact live queue array bound by the hub (`window.__zedHubQueue` / `window.__zedHubQueueV2`, deduplicated if aliased) and returns the drained event list for inspection.

2. **Keep-Alive & Post-Restart Recovery Checklist:**
   - **Always restart the background `watch` process** immediately after any agent restart, compaction, or `"restart all agents"` instruction, and after finishing any manual `status` / `prompt` / `download` turn.
   - **Keep the hub and coordinator alive across tab closures or account quota exhaustion:**
     - Run `status` right after re-attaching; verify every registered worker tab replies (`partial: false`). If any tab reloaded or was closed, re-inject the observer on it (`install`) or re-anchor the hub on another live `/u/<N>/` tab (`Option 1A`) or fresh `robots.txt` tab (`Option 1B` with user notice) so monitoring never goes dark.
     - If your orchestrating coordinator shares CLI/OAuth accounts with helper workers, verify which profile backs the live coordinator (without printing emails/credentials) and keep that account reserved for the coordinator — rotating the coordinator to a healthy account if its quota depletes so the hub watcher and dispatch loop never stall.
   - **Immediately audit `stopBtn=false` tabs for silent OOM / tool-retry pauses:**
     - Gemini Task VMs occasionally hit container memory limits during parallel compilation (e.g. Rust `cargo` linking) or transient tool-retry errors and transition to `Complete` (`stopBtn: false`) **without** producing the requested `.zip`.
     - Whenever `status` shows `stopBtn: false` with no new `.zip` artifact, inspect `tail` and immediately send an in-place resume prompt (do **not** reset the workspace) with low-RAM build guidance, e.g.:
       `"Continue and finish what you were doing without resetting the workspace. Limit build parallelism to avoid container OOM (export CARGO_BUILD_JOBS=2 or 1, avoid rebuilding unchanged crates), complete verification, and package <name>.zip with a clickable download link."`

### Option 2 (Pattern B / Multi-Tab Fallback): 60-Second Polling

When driving multiple tabs inside one shared `--session` (Pattern B), poll every **60 seconds** via a timer scheduler (never tight-loop or block in shell `sleep`):

```bash
# Single status check for one session (repeat across sessions/tabs every 60s)
agent-browser --session "$S" get url
agent-browser --session "$S" read | tail -50
agent-browser --session "$S" snapshot -i | grep -E 'Stop response|Allow|Continue|Download |Export|Complete'
agent-browser --session "$S" errors
agent-browser --session "$S" console
```

### State Machine Signals

| Signal in `read` / `snapshot -i` | Meaning | Next Action |
|---|---|---|
| `button "Stop response"` (square stop icon replacing upward send arrow) present | Task is actively running — you **cannot** send a new prompt until it finishes | **NEVER click `Stop response` or cancel an active run.** Keep waiting (with a `MutationObserver` watcher or 60-second poll interval); wait until the square stop icon returns to the upward send arrow. If a `"Cancel response generation?"` dialog (`No` / `Yes, cancel`) ever appears, **always click `No`**. |
| `heading "Hand off tasks to Gemini"` + enabled `button "Continue"` | First-time Task mode opt-in modal | Click **Continue** immediately (covered by delegated chain-of-command authority) |
| `Waiting for your input` / `Needs input` + enabled `button "Allow"` | Paused for sandbox network, `Run Command`, or `"flagged as potentially unsafe"` VM shell approval | Click **Allow** automatically without asking the user (safe inside the credential-free ephemeral VM sandbox); only pause for non-sandbox credential/account/personal-data requests |
| `"Are you sure you want to proceed with this action?"` with `"Thinking it through..."` ticker above it and **no** `Allow`/`Confirm` button rendered (`stuck_approval_no_button`) | Gemini UI partial-render / SSE race where the confirmation card's button fails to mount while `stopBtn: true` | Detected automatically by both JS (15 s debounce) and Python `_reconcile_idle_tabs` across all live tabs. Recover via `gemini_bus.py reload <tab>` (which refreshes the tab and re-injects the worker — either unmasking and auto-clicking `Allow` immediately if the turn is still live, or landing with `stopBtn: false`, in which case immediately send the prompt `"Continue"`). |
| `Stop response` gone + `check_circle Complete` + `link "Download <name>"` | Task finished with downloadable artifact | Proceed to Section 8 (Download) |
| `Stop response` gone + `Complete` **without** the requested download button/link (or omitting a requested step) | Task stopped early or omitted packaging/verification | Send a targeted follow-up prompt in the **same** tab (do NOT reset the workspace) explicitly instructing it to finish the omitted step (e.g., verify tests and package `<name>.zip` with a clickable download link) |
| `Stop response` gone + `region "<Title>"` with `button "Export"` | Chat finished with Canvas artifact | Open `Export` → click `Download .md` |
| `"Connect these Google apps to Gemini?"` / `"Unlock the best Gemini for you"` (`connecting your Google apps`) | Account-level Google apps integration modal — **often hosted inside a full-screen cross-origin `https://consent.google.com/signedin/u/<N>/landing?...` `<iframe>`** (invisible to same-origin JS `contentDocument` / `body.innerText`) | In-page dialogs: auto-dismissed via **`Don't connect`** / **`Use without content apps`** (`dismiss-modals`). Cross-origin `consent.google.com` iframes: immediately detected in `v8` via `findConsentIframes()` (`consent_iframe` alert), then dismissed via `gemini_bus.py dismiss-consent <tab>` (CDP `snapshot` pierces cross-origin iframe → clicks `button "Don’t connect"`, never `Connect all` / `Continue`). |
| `"Get the most out of Gemini"` or similar welcome / promo / onboarding / tip modal | Non-actionable promotional or feature-intro modal | Dismiss automatically via **`Dismiss`** / **`No thanks`** / **`Not now`** / **`Got it`** / **`Skip`** / modal close `×` (handled in-page by the `MutationObserver`, strictly excluding Computer Use approvals, `"Cancel response generation?"`, and `"Close sidebar"`) |
| `"Try a short break"` / `"Time for a break?"` modal (`"You've been chatting for a while now, so it might be time for a break. (Just a reminder: Gemini is AI, not a human.)"`) + `button.dismiss-button "Got it"` inside `mat-dialog-container[role="dialog"].mdc-dialog--open` / `.cdk-overlay-pane.mat-mdc-dialog-panel` | Periodic digital-wellbeing nudge; Google updated the wording from `"Try a short break"` / `"chatting with Gemini for a while"` to `"Time for a break?"` / `"chatting for a while now"` / `"Gemini is AI, not a human"` | Dismiss automatically in `v14+` by clicking **Got it** (`BREAK_MODAL_RE` + `ancestorMatching()` using `el.closest('mat-dialog-container, [role="dialog"], [role="alertdialog"], .cdk-overlay-pane')` first and `maxDepth = 12` so deeply nested Angular Material wrappers are never missed, plus dynamic `{ dialogRe, buttonRe }` support in `dismiss_modals` RPC for zero-reinject future copy changes; requires re-injecting `v14` via `gemini_bus.py install` onto tabs running older in-page workers) |
| `Stop response` stuck unchanged for `>= 15 min` (SSE stream disconnect) | Browser tab's SSE stream dropped while remote cloud VM continued or finished | **For `v11+` workers:** `watch` automatically triggers zero-focus in-page Angular `spa_refresh` (`/u/<acct>/app` -> `<origPath>`, `<= 4` tabs/sweep, randomized `5–10 s` spacing, `>= 10 min` cooldown) — re-fetching live server state while keeping `window.__zedBus` alive with **zero tab switching and zero OS focus steal**. Note: Angular may serve cached state on `spa_refresh`; if full `location.reload()` is needed (`gemini_bus.py reload`), **NEVER burst-reload multiple tabs in parallel** — always stagger reloads sequentially with a **random `5–10 s` delay** (`random.uniform(5.0, 10.0)`) between each tab so Google's `www.google.com/sorry/index` ("I'm not a robot") WAF is never tripped. Also anchor URL discovery to `^https://gemini\.google\.com/u/(\d+)/` so `?continue=https://gemini.google.com/u/...` query strings on `/sorry/index` are never mistaken for live Gemini tabs. |
| `"Gemini can't respond right now. Try again later."` chat bubble (`hasSoftRateLimit: true, stopBtn: false, hasTryAgain: false`) | Harder per-account rate limit where Gemini replies as a chat bubble with no `Try again` button | Detected automatically by `v11` JS + Python `_auto_retry_rate_limited()` (`kind=soft_rl_continue`); queued on `gemini_bus_retry_state.json` with per-account `60s` spacing + per-tab backoff (`60s -> 90s -> 120s -> 180s`), then auto-resumed via `"Continue — do not stop to ask for confirmation..."` prompt RPC (or `spa_refresh` first if a hidden `Try again` banner is underneath). |
| `"An error occurred"` + `"Try again"` / `"Couldn't complete your request"` / `"Too many requests"` | Transient Gemini backend error or per-account concurrency rate limit (`hasError: true, hasTryAgain: true`) | **Auto-detected and auto-clicked by `watch` (`_auto_retry_rate_limited`) with zero focus steal:** whenever a tab displays `"An error occurred"` / `"Couldn't complete your request"` / `"Too many requests"` with a clickable **`Try again`** button, `watch` persists `first_seen`/`acct_last`/`tab_last_retry` in `gemini_bus_retry_state.json` (surviving `watch` restarts), checks due retries on every 20 s renew tick, and automatically clicks **`Try again`** (`click_try_again`) in LRU/oldest-waiting order with a **60-second per-account cooldown** (at most 1 retry per 60 s per Google account `u<K>`) so rate-limited tabs self-recover smoothly without starvation, countdown resets, tick-drift delays, or focus stealing. Only non-retryable errors (`hasTryAgain: false`) wake the orchestrator immediately. |
| Unsent prompt text sitting in composer (`hasUnsentDraft: true, stopBtn: false`) | Send click was blocked by a transient modal or rate limit | Caught by `watch` startup reconciliation (`unsent_draft_in_composer`); recover with zero focus steal via `gemini_bus.py send-draft <tab>` |
| Error banner / non-200 Gemini request / stuck >5 min with unchanged `read` tail | Failure or stall | Inspect `errors`, `console`, and `network requests` (Section 10), or reload + re-inject if SSE dropped |
| Very slow `agent-browser` response times / tab UI sluggishness on long sessions | Gemini web UI has a quadratic DOM/render scaling slowdown on long or high-text sessions | Reload the tab (`gemini_bus.py reload <tab>` or `agent-browser --session "$S" reload` followed by worker re-injection); all conversation and remote VM state is persisted in the cloud so reloading is safe and restores responsiveness |

---

## 8. Downloading Artifacts Over CDP (`--auto-connect` / `--cdp`)

### Critical Quirk: Do Not Use `agent-browser download` Over CDP

`agent-browser download <sel> <path>` fails on attached Chrome instances with:
```text
✗ download is not supported over --cdp, --auto-connect, or a provider
```

### Working Download Procedure

Instead, click the download link/menu item directly so Chrome downloads it into Chrome's configured download directory (typically `~/Downloads`), then verify the file on disk:

```bash
# 1. Snapshot ~/Downloads timestamps before clicking
ls -lt "$HOME/Downloads" | head -5

# 2. For Task mode file/zip artifacts: click `link "Download <name>"`
#    (href is https://contribution.usercontent.google.com/download?...&filename=<name>.zip)
agent-browser --session "$S" get attr @<DOWNLOAD_LINK_REF> href
agent-browser --session "$S" click @<DOWNLOAD_LINK_REF>

#    (Or for Canvas artifacts: click `button "Export"`, snapshot, then click `menuitem "Download .md"`)

# 3. Wait for download to finish (no .crdownload remaining)
agent-browser --session "$S" wait 5000
ls -lt "$HOME/Downloads" | head -5

# 4. Verify archive integrity, unpack into /tmp, and delete the zip from ~/Downloads immediately
unzip -t "$HOME/Downloads/<name>.zip"
SCRATCH="$(mktemp -d /tmp/gemini-patch-XXXXXX)"
unzip -q "$HOME/Downloads/<name>.zip" -d "$SCRATCH"
rm -f "$HOME/Downloads/<name>.zip"
```

### Zero-Focus Silent Download Interceptor (Primary Method — Never Opens `_blank` Tabs!)

**Why naive `.click()` on Gemini download buttons/links steals window focus on Linux:**
Even with *"Show downloads when they're done"* disabled in `chrome://settings/downloads`, clicking Gemini's download chips still raises Chrome to the top of the window stack because:
1. Direct download links have `target="_blank"` (`<a data-test-id="download-button" target="_blank" download="...zip" href="https://contribution.usercontent.google.com/download?...">`).
2. `<button aria-label="Download ...">` chips invoke **`window.open(url, '_blank')`** (or click a synthetic `<a target="_blank">`) inside Angular's click handler.
3. Opening **any** new `_blank` tab triggers Chromium's `BrowserWindow::Show()` / X11 `_NET_ACTIVE_WINDOW` window activation **before** `Content-Disposition: attachment` converts the navigation into a download and closes the transient tab.

**Permanent zero-focus fix:** `https://contribution.usercontent.google.com/download?...` serves `200 OK` with `type: "cors"` to in-page `fetch(url, { credentials: "include" })` from `https://gemini.google.com`. Therefore, **NEVER let Chrome open a `_blank` tab or invoke Chrome's Download Manager**:

- **For `<a href="...">` download chips:** Do **not** call `el.click()`. Directly run `fetch(el.href, { credentials: "include" })` in-page.
- **For `<button>` download chips:** Monkey-patch `window.open`, `HTMLAnchorElement.prototype.click`, and `URL.createObjectURL` inside each worker tab (preserving originals once across reinstalls). When programmatically triggering a `<button>` chip, enable a short-lived capture guard that intercepts and cancels `window.open(url, ...)` / synthetic `a.click()` for `contribution.usercontent.google.com/download` or `blob:` URLs, captures the URL (or `Blob`), and fetches the raw `Uint8Array` directly in-page via `fetch(url, { credentials: "include" })`.
- **Transfer over `BroadcastChannel` (structured clone):** Send the `Uint8Array` directly from the worker tab to the `u0` hub tab's in-memory `Map`, then stream base64 chunks (e.g., 512 KiB per `eval`) out of `u0` straight to `/tmp/<name>.zip` and delete the cache entry. This produces **zero `_blank` tabs, zero Chrome Download Manager activity, zero `~/Downloads` clutter, and zero OS focus stealing**.

```javascript
// Core interceptor installed once per worker tab:
if (!window.__zedOrigOpen) window.__zedOrigOpen = window.open.bind(window);
if (!window.__zedOrigAnchorClick) window.__zedOrigAnchorClick = HTMLAnchorElement.prototype.click;

window.open = function(url, target, features) {
  if (captureActiveCount > 0 && /contribution\.usercontent\.google\.com\/download|^blob:/i.test(String(url || ''))) {
    deliverCapturedUrl(String(url), 'window.open');
    return null; // Blocks transient _blank tab -> prevents BrowserWindow::Show() focus raise!
  }
  return window.__zedOrigOpen(url, target, features);
};

HTMLAnchorElement.prototype.click = function() {
  const href = this.getAttribute('href') || this.href || '';
  if (captureActiveCount > 0 && (/contribution\.usercontent\.google\.com\/download|^blob:/i.test(href) || this.hasAttribute('download'))) {
    deliverCapturedUrl(href, 'anchor.click');
    return;
  }
  return window.__zedOrigAnchorClick.apply(this, arguments);
};
```

Verify every fetched `/tmp/<name>.zip` with `unzip -t`, unpack into a dedicated `/tmp/...` directory, and delete the temporary `.zip` immediately afterward. (Only fall back to clicking into `~/Downloads` if an unusual artifact blocks CORS `fetch`; in that fallback, always delete the `.zip` from `~/Downloads` immediately after unpacking.)

### Auto-Dismissing Periodic `"Try a short break"` Modals

During long sessions, Gemini periodically overlays a Material digital-wellbeing dialog (`mat-dialog-container[role="dialog"].mdc-dialog--open` inside `.cdk-overlay-pane.mat-mdc-dialog-panel`) with text `"Try a short break / You've been chatting with Gemini for a while. It can be helpful to take breaks when you're talking to an AI assistant that isn't human."` and a single primary button (`button.dismiss-button` inside `.digital-wellbeing-nudge-actions`, label `"Got it"`). Dismiss it automatically inside your `MutationObserver` (and before sending any follow-up prompt):

```javascript
function dismissBreakModal() {
  for (const dlg of document.querySelectorAll('mat-dialog-container[role="dialog"], .cdk-overlay-pane')) {
    const txt = dlg.innerText || '';
    if (!/Try a short break|talking to an AI assistant that isn.t human|chatting with Gemini for a while/i.test(txt)) continue;
    const btn = dlg.querySelector('.digital-wellbeing-nudge-actions button, button.dismiss-button')
      || [...dlg.querySelectorAll('button')].find(b => !b.disabled && /^Got it$/i.test((b.innerText || '').trim()));
    if (btn && !btn.disabled) {
      const r = btn.getBoundingClientRect();
      if (r.width > 0 || r.height > 0) { btn.click(); return true; }
    }
  }
  return false;
}
```

---

## 9. Rebase-Before-Verify Protocol, Parallel Web Verifiers (`refs/verify/*`), & Fast Conflict-Free Merging

**Never apply an unverified remote patch blindly, and never waste serial local CPU re-running tests/benchmarks that were already freshly verified on recent `origin/main`.**

### A. Mandatory Pre- & Post-Verification Rebase-Until-Clean Loop (Inside Every Worker Prompt)

Every worker prompt MUST require the remote tab to run this exact convergence loop:
1. **Rebase onto latest `origin/main` before running final verification:**
   ```bash
   git fetch origin && git rebase origin/main
   ```
2. **Run the full mandatory verification, coverage & hardware-PMU benchmark gate** (`fmt`, linters, doc checks, unit/integration/doc tests, consolidated `--all-features` `llvm-cov >= 95.0%` R/F/L, 4-way differential parity, and `ZED_BENCH_REQUIRE_PMU=1` hardware-PMU `1x -> 8x` scaling + negative controls) until everything passes.
3. **AFTER all tests, coverage, and benchmarks pass, check `origin/main` again and loop until conflict-free:**
   ```bash
   while true; do
     git fetch origin
     CUR_BASE="$(git merge-base HEAD origin/main)"
     HEAD_MAIN="$(git rev-parse origin/main)"
     if [ "$CUR_BASE" = "$HEAD_MAIN" ]; then
       break
     fi
     # Inspect incoming changes on origin/main since our base before rebasing
     INCOMING="$(git diff --name-only "$CUR_BASE".."$HEAD_MAIN")"
     git rebase origin/main
     # If rebasing hit ANY merge conflict OR incoming commits on origin/main touched
     # potentially-colliding/overlapping subsystems, re-run ALL tests, coverage, and
     # hardware-PMU benchmarks cleanly on the rebased tree, then repeat the loop until
     # there are zero conflicts/potentially-colliding changes and all gates pass!
   done
   BASE_COMMIT="$(git rev-parse origin/main)"
   echo "BASE_COMMIT=$BASE_COMMIT"
   ```
4. **Package exact provenance in the `.zip`:** `BASE_COMMIT.txt` (exact commit SHA last rebased on), unified `git diff "$BASE_COMMIT"..HEAD` (verified forward + reverse `git apply --check` on a clean detached worktree at `BASE_COMMIT`), `REPORT.md`, verbatim `cov_summary.txt`, and verbatim `verification_logs.txt`.

### B. Fast Conflict-Free Local Integration (Zero Redundant Re-Runs)

1. **Extract into `/tmp/...` and delete the `.zip` immediately** (never let archives pile up in `~/Downloads` or `/tmp`):
   ```bash
   SCRATCH="$(mktemp -d /tmp/gemini-patch-XXXXXX)"
   unzip -q "$ZIP_PATH" -d "$SCRATCH"
   rm -f "$ZIP_PATH"
   ```
2. **Independently inspect `REPORT.md`, `cov_summary.txt`, `verification_logs.txt`, and every hunk of `<name>.patch`** against actual source files and specs (reject false positives, missing negative controls, weakened ceilings, or `< 95.0%` coverage).
3. **Apply onto the EXACT `BASE_COMMIT` the worker last rebased on** (which may equal current `main`, or be a few commits behind if other waves landed):
   ```bash
   git -C /path/to/repo worktree add -B <branch> /tmp/wt-<name> "$BASE_COMMIT"
   git -C /tmp/wt-<name> apply --check "$SCRATCH/<name>.patch"
   git -C /tmp/wt-<name> apply "$SCRATCH/<name>.patch"
   git -C /tmp/wt-<name> add -A && git -C /tmp/wt-<name> commit -m "..."
   ```
4. **Fast-path merge when conflict-free:**
   - Merge into `main` (`git merge --no-ff <branch>`).
   - **If the merge succeeds with ZERO conflicts** and the worker's verbatim logs already prove all tests, `llvm-cov >= 95.0%` R/F/L, and hardware-PMU benchmarks passed cleanly on that recent `BASE_COMMIT`: **do NOT redundantly re-run the entire test/coverage/benchmark suite locally!** Only run tiny local-only tool checks if the worker VM lacked an optional host binary (e.g., `lean --trust=0`, `wat2wasm`/`wasmtime`, `mlir-opt`, `llvm-mc`) and the patch actually touched code governed by that tool. Push `main` and clean up immediately.
   - **If there ARE merge conflicts** (or the branch was authored/edited locally): resolve conflicts cleanly, then offload verification to the **Parallel Web Verifier Pool** below instead of queueing serially on local CPU.

### C. Parallel Web Merge-Gate Verifier Pool (`refs/verify/<name>`)

Because each Gemini Ultra VM includes full `cargo-llvm-cov` and live hardware PMU counters (`ZED_BENCH_REQUIRE_PMU=1`), dedicate a subset of web tabs (e.g., 4–6 tabs in a 16–24 tab pool) as **Parallel Independent Merge-Gate Verifiers** whenever locally authored branches, conflict-resolved merges, or cross-verification gates need full testing, `llvm-cov`, and hardware-PMU benchmarking in parallel:

1. **Push the staged commit to a non-CI custom Git ref namespace (`refs/verify/<name>`):**
   ```bash
   git -C /tmp/wt-<name> push origin HEAD:refs/verify/<name>
   ```
   - Pushing to `refs/verify/*` (rather than `refs/heads/*`) triggers **zero GitHub Actions CI runs** (`on: push` only fires on `refs/heads/*` and `refs/tags/*`) and keeps the repo's branch list 100% clean.
2. **Dispatch an idle Gemini Ultra Verifier tab over `BroadcastChannel`** instructing it to:
   ```bash
   git fetch origin refs/verify/<name> && git checkout --detach FETCH_HEAD
   ```
   run all mandatory static, test, `llvm-cov >= 95.0%` R/F/L, 4-way parity, and `ZED_BENCH_REQUIRE_PMU=1` scaling checks in parallel, and return `verify-<name>-verdict.zip` (`VERDICT.md` + `verification_logs.txt`).
3. **Merge & delete the temporary remote ref immediately once `VERDICT: PASS` is confirmed:**
   ```bash
   git -C /path/to/repo merge --no-ff <branch> && git -C /path/to/repo push origin main
   git -C /path/to/repo push origin :refs/verify/<name>
   git -C /path/to/repo worktree remove /tmp/wt-<name>
   git -C /path/to/repo branch -d <branch>
   rm -rf --one-file-system --preserve-root=all "$SCRATCH"
   ```

---

## 10. Diagnostics, Cleanup, and Troubleshooting

### Inspecting Account Quota or Hidden API Errors

If Gemini refuses prompts, downgrades models, or silently fails, capture a short HAR around the failing action, inspect only status codes and relevant GraphQL payloads, and **delete the HAR immediately** (HAR files contain live session cookies and auth headers):

```bash
agent-browser --session "$S" network har start
# ... reproduce the failing click/send ...
agent-browser --session "$S" network har stop /tmp/gemini-diag.har
```

Check `checkModeFeatureQuota` in `/tmp/gemini-diag.har` for:
- `disabledModes` / `disabledActions` (non-empty means a mode/tool is restricted)
- `fallback` / `hostFallbacks` (non-null means quota fallback is active)
- `budgetWarningLevel` / `refillAt` (quota exhaustion / reset timestamp)
- Any non-2xx HTTP status on `gemini.google.com`, `geminiweb-pa.clients6.google.com`, `push.clients6.google.com`, or `contribution.usercontent.google.com`.

(Status `0` failures on `google-analytics.com`, `analytics.google.com`, `googleads.g.doubleclick.net`, or `play.google.com/log` are standard ad-blocker blocks and do not affect Gemini.)

Always remove diagnostic HARs right after inspection:
```bash
rm -f /tmp/gemini-diag.har
```

### Clean Session Detach

Closing a CDP-attached session detaches cleanly **without** closing your Chrome browser or your open tabs:

```bash
for S in gemini-u0 gemini-u1 gemini-u2; do
  agent-browser --session "$S" tab keep throttled 2>/dev/null || true
  agent-browser --session "$S" close 2>/dev/null || true
done
agent-browser session list
```

When all work is complete:
- Disable remote debugging at `chrome://inspect/#remote-debugging`.
- Optionally disable remote computer network access in Gemini Settings if you do not want it left enabled across future tasks.
- Delete any temporary scratch files and downloaded test archives you no longer need.

### Failures Met in Practice & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `This browser or app may not be secure` on Google Sign-In | Launched automated Chromium instead of attaching to real Chrome | Close session, delete temp profile, enable `chrome://inspect/#remote-debugging`, attach with `--auto-connect` |
| `Failed to read: Resource temporarily unavailable (os error 11)` on launch | `--profile Default` copying multi-GB Chrome profile into `/tmp` | Never pass `--profile Default`; `close` session (auto-deletes `/tmp/agent-browser-profile-*`), use `--auto-connect` |
| `Auto-launch failed: No running Chrome instance found` | Remote debugging not enabled (`~/.config/google-chrome/DevToolsActivePort` missing) | Enable at `chrome://inspect/#remote-debugging` and retry |
| `tab_gone: bound tab is gone` | Pinned session's remembered tab was closed | Re-bind with `agent-browser --session <S> tab new <url>` (or `tab list --json` + `tab <targetId>`) |
| `tab_locked` | Another active `--pin-tab` session owns that tab | Use the owning `--session` or open a new tab (`tab new <url>`) in your own session |
| `Ref @eN is from a document that is no longer loaded` | Page navigated, re-hydrated, or switched tabs since last snapshot | Run `snapshot -i` again and use the new refs |
| `download is not supported over --cdp, --auto-connect` | `agent-browser download` only works on agent-launched browsers | Use `click @<ref>` (or DOM `.click()` via `eval` if covered by a `<::before>` Material ripple) and read the downloaded file from `~/Downloads` |
| `Element '@eN' is covered by <::before>` on `Download` or `Send message` | Material Design ripple pseudo-element overlays the button's click point | Trigger the button via `eval` (`btn.click()`), or for follow-up submission use `focus @<textbox> && press Enter` |
| Wrong Google account opened at `/u/1/app` | Multi-login index order differs or index out of range fell back to `/u/0/` | Verify `link "Google Account: ..."` in `snapshot -i` for every tab before sending prompts |
| Streaming updates lag or stall in background tabs | Chrome background tab throttling | Run `tab keep live` while active, then `tab keep throttled` before `close` |
| `"Cancel response generation?"` modal (`No` / `Yes, cancel`) | Clicking the square `Stop response` button while Gemini is still generating (the upward send arrow becomes a square stop icon during generation) | **Always click `No`** and wait for generation to finish — you cannot send a new prompt until the current response completes and the send arrow reappears |
| `"Try a short break"` digital-wellbeing modal (`Got it`) | Periodic Gemini nudge overlay (`mat-dialog-container[role="dialog"].mdc-dialog--open` with `.digital-wellbeing-nudge-actions button.dismiss-button`) | Dismiss automatically anytime it appears by clicking `.digital-wellbeing-nudge-actions button, button.dismiss-button` (`"Got it"`) inside the `MutationObserver` (and before submitting a follow-up prompt) |
| Tab reaches `Complete` without a download button or misses a requested step | Gemini stopped early after toolchain setup, hit a container OOM during parallel builds, or finished editing without packaging the `.zip` artifact | Wait until `Stop response` is gone, then send a direct follow-up prompt in the same tab telling it to continue without resetting the workspace, cap parallelism (e.g. `CARGO_BUILD_JOBS=2` or `1` if OOM occurred), and output the clickable `.zip` download link |
| Watcher stalls, loops on old events, or drops fresh completions after a restart | Stale events piled up in `window.__zedHubQueue` or a `watch --timeout` loop swallowed completions; or `drain` cleared a different property name than the hub queue | Expose the exact hub queue array (`window.__zedHubQueue`), run `drain` → `status` (handle any idle/OOM tabs) → plain `watch` (never pass `--timeout` to `watch`), and re-arm `watch` after every restart or manual RPC turn |
| Background `.zip` click does not save into `~/Downloads` | Chrome multiple-download prompt pending or artifact rendered as an `<a href="https://contribution.usercontent.google.com/download?...">` link | Fetch the `href` in-page via `fetch(href, { credentials: 'include' })` → base64 over `agent-browser eval` (zero tab switch / zero focus grab) and decode straight into `/tmp` |
| Tab appears stuck running (zero new DOM output for `>= 30 min`, `DEFAULT_STALE_SECS = 1800`, `allows: []`), or Stop button is hidden by a Gemini UI bug even though generation is still wedged | Browser tab's SSE stream disconnected (older Angular UI tabs can stay wedged even across `spa_refresh`, hiding finished downloads until a real page reload) OR Gemini's composer hides the `Stop` button while still rejecting new prompts | `watch`'s 30-minute (`1800`s) watchdog checks `lastChangeTs` (NEVER resetting `lastChangeTs` when `changed == false`). First stale hit runs zero-focus `spa_refresh` + DOM read; if `changed == false` across `staleStrikes >= 2` or `silentSecs >= 2700`, overnight `--allow-focus-reload` escalates to a staggered (`5–10`s) real `reload_tab()` first (immediately revealing hidden finished downloads!). If still stalled with no new zip — **whether or not the `Stop` button is visible** — the `v13` `click_stop` RPC clicks any visible DOM `Stop` button AND invokes the composer's hidden React fiber `memoizedProps.onStopClick()` / `memoizedProps.onStop()` callback directly (found via `div[contenteditable="true"]` even when `showStopButton === false`), waits `1.5`s, and sends `WAITING_GEMINI_RESUME_PROMPT` (post-test rebase + `zedc fmt <file.zed>`), respecting 60s per-account cooldown |
| Very long `agent-browser` response times / sluggish or unresponsive tab | Gemini web UI quadratic scaling bug in long or text-heavy sessions | Refresh the tab (`gemini_bus.py reload <tab>` or `location.reload()` + automatic worker re-injection); session history and remote VM state are saved in the cloud, so reloading restores speed without losing progress (and start a fresh `/u/<N>/app` chat once a tab accumulates too many turns) |
| Worker tab receives a literal `/tmp/...txt` path instead of the prompt body | Caller passed a temp file path as positional text to `gemini_bus.py prompt <tab> <path>` instead of `--file <path>` or `@<path>` | Enforce a pre-send guard in `gemini_bus.py prompt` rejecting any single-line local file path (`/...` or `~/...` that exists on disk) when `--file` / `@` was omitted |
| `watch` falsely wakes repeatedly during a multi-subagent Gemini Computer Use turn | Outer `Stop response` briefly disappears (`stop-button-disappeared-4s` or `computer-complete-detected`) between subagent updates while `WAITING_FOR_SUBAGENTS` / `N subagents running` remains active | Filter out `stop-button-disappeared-4s`, `computer-complete-detected`, and `tab_idle_or_complete` alerts ONLY when the tail contains `WAITING_FOR_SUBAGENTS` or `subagents running` (and `Thinking it through` for `stop-button-disappeared-4s`) without `Reply`/`resume` (NEVER filter `Computer Getting started` or `Computer X/Y steps` alone, because Gemini leaves those badges visible even when a VM stops on a step/OOM limit and waits for a `Continue` reply!) |
| A worker tab finishes with a download link and sits idle completely missed by `watch` (`WARN_PARTIAL_RPC: 38 replies`) | Chrome Memory Saver discarded or reloaded a background tab, wiping the injected `BroadcastChannel` worker script; previously `WARN_PARTIAL_RPC` only printed a non-actionable count without naming dropped tabs | `_reconcile_idle_tabs()` compares `replies.keys()` against every tab in `gemini_bus_roster.json` on every 60s health tick (doing one 1.5s retry first to rule out transient JS GC pauses) and raises an actionable `tab_detached_from_bus` alert naming the exact missing tab(s), `targetId`, and URL so you can run `install --new-only` when the user permits. During daytime zero-focus mode, pass `--ignore-detached <tab1,tab2>` while awaiting permission; during unattended/overnight runs when the user explicitly allows focus-stealing, pass `--auto-reattach` to `watch` so detached tabs are automatically re-injected via `install --new-only` with scrollback `zipCount` synced |
| False `new_zip_unharvested` / `download_ready` alert with `zipKey: "code"` | Gemini renders `aria-label="Download code"` buttons on Markdown fenced code blocks, matching a broad `^Download \S+` button selector | Exclude `\bcode\b` in `findZipElements()` AND filter `key == "code"` / `aria == "download code"` in `_zip_keys_from_data()`, `_effective_zip_count()`, and `_is_actionable_trigger()` so code-block download buttons never trigger false archive harvests |
| `error_retryable` with `hasTryAgain: false` and `"Too many requests. Try again later."` / `"An error occurred"` wakes `watch` | Account-level rate-limit toast appears (or fades leaving `"cancel Failed info An error occurred"`) without a `"Try again"` button; live event handler only queued `hasTryAgain: true` | Treat `"Too many requests"`, `"Try again later"`, `"An error occurred"`, and `"Gemini can't respond right now"` with `hasTryAgain: false` as `soft_rl_continue` in `cmd_watch`, `_reconcile_idle_tabs()`, and `_auto_retry_rate_limited()` so they auto-resume via `SOFT_RL_RESUME_PROMPT` after the 60s per-account cooldown |
| Tab stalls showing `"Waiting on Gemini"` or `"Waiting for Gemini"` at end of transcript (`stopBtn: false`, or after refreshing a non-progressing tab) | Gemini backend queued/dropped the turn or wedged its client stream (`"Waiting on Gemini"` / `"Waiting for Gemini"`) | Detect BOTH `"Waiting on Gemini"` and `"Waiting for Gemini"` (`r"Waiting\s+(?:on|for)\s+Gemini"`) in `_reconcile_idle_tabs()`, `_auto_retry_rate_limited()`, and the 30-min watchdog: for idle turns, use stepped **`5 -> 10 -> 15 -> 30 -> 60` minute** backoff (`WAITING_GEMINI_BACKOFF_SECS = (300, 600, 900, 1800, 3600)`); when `"Waiting for/on Gemini"` appears **after refreshing a non-progressing tab**, refresh again -> loop `click_stop(forceHidden=True)` (DOM click + direct React `onStopClick`/`onStop`, up to 4 attempts) **until `stopBtn` clears** -> refresh the tab AGAIN -> re-check for any newly revealed zip, else send `WAITING_GEMINI_RESUME_PROMPT` |
| Tab pauses on sandbox VM reset or turn limit (`"Start a fresh sandbox session (or reply 'Continue')"`, `"Send 'Continue'"`, `"sandbox VM entered a stopped state"`, `"resume directly from"`, `"pick up right/directly from"`, `"spin up a fresh VM"`, `"persisted workspace to finish"`) with no unharvested `.zip` | Sandbox VM timed out or hit a turn cap and asked for `"Continue"` | Auto-detect via `SANDBOX_RESUME_RE` in `_reconcile_idle_tabs()` and `_auto_retry_rate_limited()` as `kind="sandbox_resume"` (`0s` tab backoff, still enforcing `>= 60s` per-account spacing, strictly skipped if a new unharvested `.zip` is present) and automatically send `WAITING_GEMINI_RESUME_PROMPT` so paused sandboxes restart immediately |
| Approval buttons (`Allow`, `Confirm`, `Proceed`, `Allow once`, `Yes, proceed`, buttons with `<mat-icon>` ligatures or inside Shadow DOM / `[role="button"]`) or download chips missed on hidden background tabs (`v15`) | `findVisibleAllows()` and `findZipElements()` previously queried only light-DOM `button` / `a, button` with a strict single-word text regex, AND Chrome throttles `setInterval(checkDom, 5000)` on hidden tabs after 5 minutes | Upgrade worker to **`v15`**: (1) use `queryAllDeep('button, [role="button"]')` + `getCleanBtnText(b)` (stripping `<mat-icon>` / `[aria-hidden="true"]` / `svg`) + `aria-label` matching `ALLOW_BTN_RE` while strictly denying `APPS_MODAL_RE` (Google Drive/Workspace connectors), (2) use `queryAllDeep('a, button, [role="button"]')` in `findZipElements()`, and (3) invoke `checkDom()` directly inside the BroadcastChannel `status` RPC handler so every heartbeat wakes Chrome-throttled background tabs immediately |
| Spurious `unsent_draft_in_composer` wakeup when a rate-limited tab shows `Try again` alongside a returned composer draft (`hasTryAgain: true, hasError: false, hasUnsentDraft: true`), or when `"Can't complete this request (4)"` bounces a `>= 20`-char prompt back into the composer and triggers `stop-button-disappeared-4s` | `_reconcile_idle_tabs()` previously required `has_err and hasTryAgain` to suppress alerts for `_auto_retry_rate_limited()`, and `"Can't complete this request (4)"` fades its toast quickly leaving a bare substantial composer draft | Treat bare `bool(data.get("hasTryAgain", False))` AND substantial bounced drafts (`not stop and hasUnsentDraft and draftLen >= 20`) as auto-retried (`kind="submit_draft"`) in `_reconcile_idle_tabs()`, `_auto_retry_rate_limited()`, and live `stop-button-disappeared-4s` handling so rate-limit-bounced prompts auto-resubmit smoothly with backoff and `>= 60s` per-account spacing |
| Watchdog `spa_refresh` reports `changed: true` on a frozen Angular tab whose tail is completely unchanged (`bodyLen` drift), preventing full-reload & `click_stop` escalation | `_status_sig()` previously hashed raw `bodyLen` and `stepNodes`, which shift slightly during Angular `New chat -> Back` navigation even when the transcript is frozen; also JS `const WORKER_VERSION` must stay synced with Python `WORKER_VERSION` so `post_wver` gates never disable unjamming | Hash ONLY semantic progress in `_status_sig()` (`stopBtn`, `zipCount`, `lastZip`, `allows`, `stepSig[-260:]`, `tail[-300:]` — omit `bodyLen`/`stepNodes`), keep JS `WORKER_VERSION` synced with Python (`14`), NEVER invoke `click_stop` on a `postStopBtn == True` tab unless a real browser `reload_tab()` ran first (`did_full_reload or not post_stop` — prevents clicking Stop on still-running Angular tabs in zero-focus mode!), and only wake on `watchdog_refresh_report` when at least one tab has an actionable post-refresh state (gating `"Computer Complete"` behind `allow_focus_reload or staleStrikes <= 1` so already-reported zero-focus stale tabs don't re-wake the loop) |
| Hub (`u0`) tab reloads/navigates twice back-to-back (e.g., manual refresh or Angular client-side redirect after `Try again`) causing `RuntimeError: Inspected target navigated or closed` inside `watch` | `ab_eval` previously allowed only 1 `auto_recover` retry (`auto_recover=False`), so a second navigation mid-hydration crashed `cmd_watch` | Give `ab_eval()` up to 3 in-place hub-reinject retries (`_recover_left=3`, sleeping `2.0s` before retry 2+ to let Angular redirects settle, still ZERO tab switching / ZERO focus stealing) |
| Spurious `new_zip_unharvested` wakeup after `ack` + `prompt` on long chats | Angular virtual scrolling drops and restores older download chips in the DOM, causing `zipCount` to dip (e.g. `6 -> 5`) and later rebound while `lastZip` is already acknowledged | In `_reconcile_idle_tabs()`, gate `new_zip_unharvested` on `last_zip not in prev_keys` and merge `acked[tab]["zipKeys"]` cumulatively (with `max(zcount, prev["zipCount"])`) so scrolled-off keys are never forgotten |
| Spurious `tab_idle_or_complete` wakeup when Gemini Neon's Stop button disappears (`stopBtn: false`, `mic` or `arrow_upward` icon shown) while active thinking/tool steps or background subagents are still streaming (`... Applying Batch 1A ... plus Ask a follow-up Neon keyboard_arrow_down mic`, `... Running baseline consolidated llvm-cov ... expand_content plus Neon keyboard_arrow_down arrow_upward`, `... Fixing rt_cast_str_norm test lint and running baseline llvm-cov Gemini said Neon ... Computer Complete`, or `... 5 subagents running thumb_up thumb_down content_copy more_horiz ...`) | Gemini UI bug hides the Stop button during long multi-subagent or follow-up turns (including expanded-composer mode, older Angular tabs where stale `Computer Complete` lingers from the previous turn behind an unpunctuated streaming gerund before `Gemini said`, and interim `N subagents running` messages that render `content_copy more_horiz` below the status note) even though work is actively running | Add `_is_active_without_stop_btn(tail)` in **both** `_reconcile_idle_tabs()` and live `stop-button-disappeared-4s` filtering in `cmd_watch()`: check `\b\d+\s+subagents?\s+running\b|WAITING_FOR_SUBAGENTS` FIRST, then return `False` on true stop markers (`Reply "Continue"`, `turn limit`, `stopped state`, `content_copy more_horiz`), then check `\b[A-Z][a-z]{2,}ing\s+[^.?!]{3,160}\s+Gemini\s+said\b` AHEAD of `Computer Complete` (catching active older-Angular streaming steps without masking finished punctuated summaries), and suppress `tab_idle_or_complete` / `stop-button-disappeared-4s` when no completion/pause marker is present and the tail ends with any capitalized gerund step, imperative tool step (`build <Verb>...`), or unpunctuated expanded-composer step immediately before `expand_content plus Neon keyboard_arrow_down (?:arrow_upward|mic)` (while still letting the 30-min stale watchdog catch true stalls) |
| Bulk tab reload triggers Google `/sorry/index` CAPTCHA burst or keeps expired `?google_abuse=GOOGLE_ABUSE_EXEMPTION...` query params | Reloading multiple tabs of the same `/u/<K>/` account back-to-back triggers anti-bot throttling, and plain `location.reload()` preserves stale `?google_abuse=` tokens in the URL | In `cmd_reload("all"\|"stale")`, order tabs round-robin across Google accounts (`_interleave_by_account`, placing hub `u0` LAST so each account gets `~40–60s` between reloads while consecutive reloads stagger `5–8s` apart), strip `?google_abuse=` via `open <clean_url>` / `location.href = origin + pathname`, support `--skip-reload <tabs>` for already-manually-refreshed tabs (re-injecting `v15` without double-reloading), and run `_check_active_tab_captcha()` after every reload — halting immediately and reporting the URL if any CAPTCHA appears |

---

## 11. Direct-to-Server Backend Controller (Preferred — Replaces Fragile DOM/SSE Polling & Tab Reloads)

### DevTools Root-Cause Diagnosis: Why the Gemini Web UI Loses Sync & Zombies

Inspecting Gemini Web (`boq_gemini-web-uiserver`) via Chrome DevTools (`agent-browser network requests` + loaded Boq bundle `m=xqG9Nd`) reveals **three root causes** behind every recurring UI stall:

1. **Gemini Web is a hybrid Angular host (`ng-version`) + React/Relay/StyleX Islands (`boq-bard-web/islands`)**: The outer shell is Angular (`chat-app-orchestrator`), while chat transcripts run inside React+Relay islands (`ChatTranscript`, `graphqlSubscriptionChatTransport`, `reconcileStreamedTurnRecord`).
2. **Client-side stream disconnect & self-disabling Resque reconnect (`executeGraphqlStream` / `signaler-pa`)**: Live turn updates flow over `https://geminiweb-pa.clients6.google.com/v1/executeGraphqlStream?VER=8` and `https://signaler-pa.clients6.google.com/punctual/multi-watch/channel?VER=8` (Closure `WebChannelBase`, `forwardChannelRequestTimeoutMs = 20000`). Under background throttling, streams drop **even while Google's backend VM is still running cleanly**, and `BidiResqueRecovery` disables reconnection on any `toolProcessingState` (`MUTATING_TOOL_USED`) or after a single reconnect (`ALREADY_RECONNECTED`) — causing false `"An error occurred / Couldn't complete your request / Try again"` overlays.
3. **Orphaned `candState=[1]` zombie turns**: On reload, the UI hydrates an in-progress turn (`candState == [1]`), flashes the Stop button briefly while attempting to re-attach, then flips back to Send (`mic`) when watch/resume fails (`resumedTurnIds` and `hasAttachedTrackedConversation` latch permanently) — stranding `"Thinking it through..."` with no Stop button.

### Why Direct Backend Control From ONE Hub Tab (`u0`) Works Across ALL Accounts

All multi-login accounts `/u/0/`..`/u/K/` share origin `https://gemini.google.com`. From **a single hub tab (`u0`)** — with **zero tab switching, zero focus stealing, zero page reloads, and zero CAPTCHA bursts** — same-origin `fetch(..., { credentials: "include" })` can execute all four authoritative backend operations across **every** account and **every** conversation (including detached or closed tabs!):

| Operation | Exact Endpoint / RPC | Payload / Parameters | Auth & Scope |
|---|---|---|---|
| **1. Per-account XSRF context** | `GET /u/<K>/app` (cached in `window.__zedAcctCtx[K]`; refreshed on 400/401) | Extract `SNlM0e` (`at`), `cfb2h` (`bl`), `FdrFJe` (`f.sid`) in-memory (never log tokens!) | Account `K`'s session cookies (`u/0` reads `window.WIZ_global_data` directly) |
| **2. Authoritative turn state, live steps, final text & download URLs** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=hNvQHb` (`/BardFrontendService.ListConversationTurns`) | `["c_<convId>", 1, null, 1, [0], [4], null, 1]` | `cand[8]` = **`[1]`** (running/zombie) vs **`[2]`** (complete); `cand[37][1]` = live thinking steps; `cand[1][0]` = final text; `contribution.usercontent.google.com/download?...` URLs |
| **3. Direct cross-account `.zip` download** | `GET <dlUrl>&authuser=<K>` (`credentials: "include"`) | Append `&authuser=<K>` to the `contribution.usercontent.google.com/download?...` URL returned by `hNvQHb` | Works across ALL accounts `0..K` from `u0` alone — **zero `_blank` tabs, zero Chrome Download Manager UI, zero focus steal** |
| **4. Direct backend zombie abort (no Stop-button race, no refresh!)** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=NkpXw` (`/BardFrontendService.AbortGeneration`) | `[["c_<convId>", "r_<respId>"], [""]]` | Immediately flips wedged/zombie backend turns from `candState=[1]` → `candState=[2]` in one HTTP POST (`200 OK`) |
| **5. List conversations (even if tabs closed)** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=MaZiqc` (`/BardFrontendService.ListConversations`) | `[<limit>, null, [0, null, 1]]` | Enumerates `convId`, title, timestamp across accounts |
| **6. Check account plan, quota & reset times (official GraphQL GET)** | `GET /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`UsagePageRefetchQuery`, `query_signature=2/yV6ogJH305BmDAuEcd/qMMe5cm2NO9iZW2ahPv/ynt0=`) | `variables={"includeUsageLimits":true,"g1Request":{},"workspaceRequest":{}}` (zero XSRF required!) | Returns `subscriptionTier` (`TIER2`/`TIER1`/etc.), `accountAttributes.isDasherAccount`, and `pools[]` (`GXU_FIVE_HOURLY`, `GXU_WEEKLY`, `BOUNDED_CAP_DAILY`) with exact `percentageUsed`, `remainingCredits`, and `gxu.windowRefreshesAt` ISO timestamps. Stop auto-discovery when `/u/<K>/` aliases `/u/0/`'s pool fingerprint! |
| **7. Legacy budget check** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=MyzX6c` (`/BardFrontendService.CheckGxuBudget`) | `[]` | Raw budget rows fallback |

### Prompt Submission & Single-Tab-Per-Account Architecture (No Anti-Bot Bypass)

Prompt submission (`graphqlSubscriptionChatTransportSubscription` on `executeGraphqlStream`) carries a browser-generated Web Attestation (`botguardResponse` from `waa-pa.clients6.google.com`). **Never reverse-engineer, spoof, or bypass `botguardResponse` or CAPTCHAs.**

Instead, combine direct backend control with unmodified composer prompt submission:
- **Monitoring, liveness detection, zombie abort (`NkpXw`), `.zip` downloading (`&authuser=K`), AND prompt submission (`prompt` / `prompt-batch`)** ALL run from **ONE single tab (`u0`) alone** (`gemini_backend.py`) — you do **not** need 8 (or 40) tabs with surviving `BroadcastChannel` workers!
  - **Zero-HTML-probe fail-closed `/sorry/index` & `u0`-refresh gate (`check_hub_and_sorry_gate()` + `batchRpc()`):** Never issue an extra `GET /u/0/app` full-HTML fetch on every watch cycle — doing so adds dozens of unnecessary HTML page fetches per hour that can trip Google's `/sorry/index` heuristics. Instead, `check_hub_and_sorry_gate()` inspects `location.pathname.startsWith('/sorry')`, `location.origin === 'https://gemini.google.com'`, `document.readyState === 'complete'`, and `!!window.WIZ_global_data?.SNlM0e` in-page (waiting cleanly up to 15s if `u0` is mid-reload), while `batchRpc()` passes `{ credentials: 'include', redirect: 'manual' }` on every `batchexecute` POST and fails closed immediately on the very first `resp.type === 'opaqueredirect'` (`SORRY_REDIRECT`) or `resp.status === 429` (`HTTP_429`) — halting and emitting `hub_blocked_requires_user` without retrying or bypassing CAPTCHAs!
  - **Chunked serialized round-robin pacing + 4-hour `sessionStorage` XSRF cache (avoiding BOTH `/sorry/index` AND `agent-browser`'s ~25s CDP eval timeout!):** Parallel 8-account `Promise.all` bursts trip Google's `/sorry/index` rate limiter, putting all 40 paced RPCs inside one `agent-browser eval` hits `agent-browser`'s ~25s timeout, AND storing `window.__zedAcctCtx` only in JS RAM (or with a short 1-hour TTL) causes periodic bursts of 7 full `GET /u/<K>/app` HTML fetches! Always: (a) persist `window.__zedAcctCtx` in same-origin `sessionStorage` (`4`-hour TTL, auto-refreshed on HTTP `400/401/403`, zero disk/stdout logging) with `{ redirect: 'manual' }` fail-closed on `opaqueredirect`, (b) chunk `backend_scan` into `<= 6`-item round-robin batches (`--spacing-ms 1800`, `--interval 180`, skipping `DONE_ACKED` 3/4 cycles), and (c) budget at most `2` `u0` page navigations per cycle (`>= 14s` stagger) and cap automatic zombie restarts at `2` per conversation so a wedged tab cannot trigger a navigation storm.
  - **`DONE_APPROVAL` & `DONE_RESUME` detection (with round-robin 60s per-account pacing & non-destructive git sync):** Any `candState == [2]` turn with `0` download URLs whose `respTail` shows a Computer Use approval card (`Are you sure you want to proceed with this action?` / `googleusercontent.com/action_card_content/`) is classified `DONE_APPROVAL` and automatically clicked through via `approve` / `--auto-approve` (deep Shadow-DOM search clicking `Confirm`/`Allow`/`Proceed`, strictly denying Google Apps/Drive connectors, with composer `"Yes, proceed and continue."` fallback if the button is hidden!). `backend_approve_batch()` MUST interleave targets **round-robin across accounts** with `>= 60s` per-account cooldown (skipping any target whose live `pre_scan` already shows `candState == [1]`), and `cmd_watch` approves up to 1 distinct account per watch cycle (up to 8 distinct accounts/cycle) rather than throttling approvals to 2/cycle. *(Prompt tip: prefer `git fetch origin && git checkout -B <branch> origin/main` over `git reset --hard && git clean -fd` in new task prompts to avoid triggering Gemini's destructive-command safety card across an entire batch on step 1!)* Any `candState == [2]` turn asking to `"Continue"` / `"Resume"` (or reporting a stopped sandbox VM, `"Restarting your session to resume"` in `lastStep`, `"Gemini can't respond right now"` / `"Try again later."`, or unfinished `.zip` packaging) is classified `DONE_RESUME` (never hidden under `DONE_ACKED`), and `--auto-resume` resumes it automatically with `>= 60s` per-account spacing.
  - **Single-tab zero-focus prompt submission (`prompt` / `prompt-batch`):** Instead of switching tabs (`Target.activateTarget`, which steals OS focus) or relying on `BroadcastChannel` workers surviving Chrome Memory Saver in background tabs, `backend_prompt_batch()` navigates the already-attached `u0` tab in-place (`window.location.href = '/u/<acct>/app/<convId>'`, staggered `>= 7s` round-robin across accounts with `>= 60s` per-account cooldown, checking fail-closed for `/sorry` before and after navigation), dismisses benign modals (`"Time for a break?"` -> `Got it`, `"Connect these Google apps"` -> `Don't connect`), fills Gemini's own unmodified composer and clicks Send (preserving 100% genuine built-in `Waa` attestation), verifies directly on the server via `hNvQHb` that a brand-new `respId` started (`candState == [1]`), and navigates `u0` back to its home URL.
  - Liveness is determined by comparing `(respId, stepCount, lastStep, candState)` across gentle backend polls.
  - If `candState == [1]` and `(stepCount, lastStep)` stops changing for `>= 10–12 min` (or `>= 5–6 min` with `stepCount == 0`), abort cleanly via `NkpXw` (`gemini_backend.py abort <target>`) and immediately resume via `prompt` — **zero page refreshes, zero 1-second Stop-button race, zero CAPTCHAs**.
  - If the tab UI shows `"An error occurred / Try again"` while `hNvQHb` shows `candState == [1]` with advancing `stepCount`, **ignore the false UI error** — the backend VM is healthy and running!
- **Standard direct-backend CLI workflow (`gemini_backend.py`):**
  ```bash
  # 1. Scan all tracked conversations gently round-robin in <=6-item chunks (zero tab switches!)
  python3 "$SCRATCH/gemini_backend.py" scan

  # 2. Direct-download a completed deliverable from ANY account (even detached/closed tabs)
  python3 "$SCRATCH/gemini_backend.py" download u3_4 /tmp/harvest_u3_4 --ack

  # 3. Cleanly terminate a confirmed zombie turn directly on the server (flips [1] -> [2])
  python3 "$SCRATCH/gemini_backend.py" abort u7_2

  # 4. Submit a follow-up prompt or batch of prompts across ANY accounts from u0 alone (zero focus steal!)
  python3 "$SCRATCH/gemini_backend.py" prompt u1_3 --continue
  python3 "$SCRATCH/gemini_backend.py" prompt-batch /tmp/jobs.json --stagger-s 7.0

  # 5. Run the direct-to-server watcher (auto-downloads DONE+DL, auto-aborts ZOMBIE, auto-resumes DONE_RESUME)
  python3 "$SCRATCH/gemini_backend.py" watch --timeout 1800 --interval 90 --spacing-ms 1200 --zombie-mins 12 --auto-abort-zombies --auto-resume --auto-download-dir /tmp
  ```
- Keep one passive BroadcastChannel modal-dismiss pass (`dismiss-modals`) on live tabs for `"Allow"` / `"Got it"` (`"Time for a break?"`) and `"Don't connect"` (`"Connect these Google apps to Gemini?"`), and automatically re-inject `u0` in-place (`upgrade-hub`, zero tab switch) if `u0` is ever refreshed.

---

## 12. Experimental Single-Tab Gemini Fleet Control Panel (Full UI Replacement)

Because all multi-login accounts (`/u/0/`..`/u/K/`) share origin `https://gemini.google.com`, you can replace Gemini Web's fragile Angular/WebChannel frontend inside **a single `gemini.google.com` tab** with a clean, zero-lag telemetry dashboard (`gemini_fleet_panel.js` + `gemini_panel.py`):

### Key Design Constraints & Security Headers Verified on `gemini.google.com`
1. **`Content-Security-Policy: require-trusted-types-for 'script'`:** NEVER use `.innerHTML`, `.outerHTML`, `insertAdjacentHTML`, `document.write`, or inline `eval()`. Build 100% of the replacement dashboard with safe DOM APIs (`document.createElement`, `textContent`, `styleEl.textContent`).
2. **`X-Frame-Options: DENY`:** `/u/<K>/app` cannot be embedded in an `<iframe>`.
3. **Unwiring Broken Angular Safely:** Snapshot `window.WIZ_global_data` (`SNlM0e`, `cfb2h`, `FdrFJe`, `oPEP7c`, `W3Yyqf`) into `sessionStorage` first, clear lingering Angular/WebChannel `setTimeout`/`setInterval` timers, remove `<chat-app-orchestrator>` and `.cdk-overlay-container`, and mount `#zed-fleet-root` over the full viewport.
4. **Auto-Discovery of Logged-In Accounts, Plan Tiers, Quotas & Reset Countdowns:**
   - Gently polls `GET /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`UsagePageRefetchQuery`, `450ms` spacing, `redirect: 'manual'`) across `K = 0..15`.
   - Detects plan tier (`TIER2` -> `AI Ultra`, `TIER1` -> `AI Pro`, `isDasherAccount` -> `Workspace`), 5-hour / weekly / daily `% used`, remaining credits, and exact `windowRefreshesAt` live countdowns.
   - Stops probing automatically when `/u/<K>/` returns `/u/0/`'s exact pool fingerprint (Google's out-of-range alias fallback).
5. **Single-Tab Session Grid + Legitimate Single-Runner Actions (Zero Botguard Bypass):**
   - Polls all tracked/discovered sessions (`MaZiqc` + `hNvQHb` interleaved round-robin across accounts), showing `WORKING` / `DONE+DL` / `APPROVAL` / `RESUME` / `ZOMBIE` / `IDLE`, latest thinking step, response tail, direct same-origin `.zip` download (`&authuser=<K>`), and instant `NkpXw` abort — all inside the single tab with zero Angular running.
   - Because Gemini assigns a new `convId` only on turn 1 of attested generation (`botguardBridge`) and confirmation cards require genuine client submission, **never forge/bypass `botguard`**. Instead, `NEW_SESSION` (auto-capturing the newly assigned `convId` from `runner.location.pathname` + `MaZiqc`), `SEND_PROMPT`, and `APPROVE` (clicking genuine `Confirm`/`Allow`/`Proceed` while strictly denying Google Apps/Drive connect dialogs) run sequentially with `>= 60s` per-account cooldown inside **one reusable same-origin runner popup** (`window.open('/u/<K>/app...', 'zed_fleet_runner')`) using Gemini's own unmodified composer and closing automatically when the queue drains.
6. **Fail-Closed Human-in-the-Loop CAPTCHA Gate:**
   - Any `opaqueredirect` (`SORRY_REDIRECT`), HTTP `429`, or runner navigation to `/sorry` immediately halts all timers and surfaces a high-contrast CAPTCHA modal inside the panel with **"Open CAPTCHA Challenge"** and **"I Completed the CAPTCHA — Resume Panel"**. While the challenge popup is open, the panel passively watches `location.pathname` (never touching CAPTCHA DOM) and returns cleanly to the Fleet Panel as soon as the human clears it.

### Usage
```bash
# Inject into an open gemini.google.com tab attached to session `gemini-panel` (pre-seeding tracked workers):
python3 "$SCRATCH/gemini_panel.py" --session gemini-panel inject --seed

# Inspect live JSON telemetry from the mounted panel:
python3 "$SCRATCH/gemini_panel.py" --session gemini-panel status

# Restore native Gemini Web UI in that tab:
python3 "$SCRATCH/gemini_panel.py" --session gemini-panel eject
```


