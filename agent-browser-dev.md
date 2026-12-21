---
name: agent-browser-dev
description: Orchestrate multi-account Google AI Ultra coding & compute fleets across FIVE coordinated resources: (1) Gemini Web UI (`gemini.google.com`) across all `/u/<K>/` accounts from ONE single tab via 100% direct same-origin GraphQL & batchexecute APIs + Trusted-Types-safe Fleet Control Panel (up to 15 Task workers/Ultra account, always maxed first); (2) `pi` CLI via Gemini API keys (`--provider google`); (3) `pi` CLI via Google AI Ultra 3P OAuth (`--provider google-ai-ultra`, isolated `~/.pi/profiles/<name>`, separate monthly pool); (4) commandline `agy` CLI multi-account OAuth (isolated `HOME=~/.agy/profiles/<name>`, `--no-server`, fallback ONLY once `pi` API + 3P OAuth pools are exhausted); and (5) multi-account Google Colab `--high-mem` (`hm`) farm (isolated `~/.colab/profiles/<name>` per Ultra account for non-PMU builds, tests, fuzzing, coverage, and GPU runs). Always runs a mandatory startup cross-account survey (`fleet_resources.py survey`) detecting missing/expired logins in both directions and prompting exact login commands.
---

# Multi-Resource AI Ultra Fleet Orchestrator (`Gemini Web UI` + `pi OAuth/API` + `agy CLI` + `Multi-Account Colab Offload`)

This skill documents the unified **multi-account, multi-resource** orchestration protocol across all Google AI Ultra accounts running **simultaneous parallel lanes**:

1. **Lane A (ALWAYS ON — Browser-Backed Web UI):** Gemini Web UI (`gemini.google.com`, up to `15` concurrent Task workers per Ultra account) driven from **one single attached Chrome tab** via direct-to-server GraphQL & `batchexecute` APIs (`gemini_backend.py` + Single-Tab Fleet Control Panel). These burn tokens so slowly they are almost impossible to exhaust — **keep ALL available browser-backed slots busy continuously**.
2. **Lane B — Stage B1 (RUN SIMULTANEOUSLY IN PARALLEL WITH LANE A):** At the **exact same time** as the browser-backed slots, run **BOTH** `pi` CLI via **Gemini API keys** (`--provider google`, per-account `~/.pi/profiles/<name>` or `~/.pi/api-keys/<name>.key`) **AND** `pi` CLI via **Google AI Ultra 3P OAuth** (`--provider google-ai-ultra`, per-account `--agent-dir ~/.pi/profiles/<name>`, 7-day OAuth renewal — separate pool from BOTH Web UI and `agy`) until BOTH pools are exhausted.
3. **Lane B — Stage B2 (AUTOMATIC SWITCH ONCE STAGE B1 IS EXHAUSTED — STILL IN PARALLEL WITH LANE A):** Once no `pi` API-key or `pi` 3P OAuth credit remains, switch Lane B (still running **in parallel** with the browser-backed Web UI slots) to **parallel commandline `agy` CLI worker sessions**, each logged into a distinct account (`HOME=~/.agy/profiles/<name>`, `--no-server --model gemini-4-neon-xhigh`).
4. **Compute Offload Lane (PARALLEL NON-PMU COMPUTE ONLY):** Multi-account **Google Colab `--high-mem` (`hm`) farm** (`~/.colab/profiles/<name>`, isolated `CLOUDSDK_CONFIG`, `GOOGLE_APPLICATION_CREDENTIALS`, and `--config sessions.json`, driving up to the max `hm` VMs per Ultra account — typically `5` × `8-core / 50 GB RAM / 226 GB disk` per Ultra account — for heavy builds, fuzzing, test suites, `llvm-cov`, and GPU benchmarks; NEVER for `ZED_BENCH_REQUIRE_PMU=1` hardware-PMU runs).

**Do NOT use multi-tab DOM polling, `MutationObserver` scraping across 40 tabs, manual Download/Stop/Try-Again clicking, or tab reloads.** Gemini Web's Angular/WebChannel frontend drops live streams under background throttling, strands `candState=[1]` turns without a Stop button, and degrades quadratically on long transcripts. Because all `/u/0/`..`/u/K/` accounts share origin `https://gemini.google.com`, **one single attached tab** handles monitoring, quota discovery, `.zip` downloading, zombie aborting, and clean UI replacement across every account and every conversation with zero tab switching and zero focus stealing.

Verified on `agent-browser 0.45.0`, Google Chrome `159`, `pi`, `agy`, and `google-colab-cli 0.8.1` on Linux (X11).

### Bundled Scripts (`agent-browser-dev/`)

All executable scripts and the visualizer bundle live directly alongside this skill in [`agent-browser-dev/`](agent-browser-dev/):

| File | Purpose |
| :--- | :--- |
| [`agent-browser-dev/fleet_resources.py`](agent-browser-dev/fleet_resources.py) | **Unified Multi-Resource Survey, Login Helper, Priority Dispatcher & Multi-Account Colab Farm** (`survey`, `login <agy\|pi-oauth\|pi-api-key\|colab> <profile>`, `run-pi`, `run-agy`, `dispatch`, `colab <status\|provision\|exec\|reap>`). Enforces the mandatory startup cross-account survey and strict Tier-1 → Tier-2A/2B → Tier-3 dispatch priority. |
| [`agent-browser-dev/gemini_backend.py`](agent-browser-dev/gemini_backend.py) | 100% zero-tab multi-project direct-to-server CLI controller (`scan`, `quota`, `prompt`, `prompt-batch`, `claim`, `release`, `list-free`, `tag-project`, `approve`, `new-worker`, `audit-effort`, `download`, `abort`, `ack`, `list-convs`, `sync-panel`, `watch --project <proj>`) using `executeSubscription`, `SavedConversationPageQuery`, `UsagePageRefetchQuery`, `useDeleteConversationMutation`, and `batchexecute` RPCs. |
| [`agent-browser-dev/gemini_panel.py`](agent-browser-dev/gemini_panel.py) | Injector & CLI (`inject`, `status`, `seed`, `eject`) that unwires Gemini Web's Angular UI on the single attached tab and mounts the Trusted-Types-safe Fleet Control Panel visualizer (with `gemini_pool.lock` serialization). |
| [`agent-browser-dev/gemini_fleet_panel.js`](agent-browser-dev/gemini_fleet_panel.js) | Single-Tab Multi-Project Gemini Fleet Control Panel bundle (compact quota & worker-pool cards, color-coded per-worker project badges removed on session close, `FREE` unnamed slot tracking, `+ worker` / `- worker` pool sizing, live status grid with zero `UNKNOWN` status-loss wipes, `Inspect` modal, `BroadcastChannel` sync, and fail-closed CAPTCHA gate). |
| [`agent-browser-dev/sandbox_mbx_env.sh`](agent-browser-dev/sandbox_mbx_env.sh) | Project-agnostic multi-project shared-VM Mr. Boxington (`mbx` v2.2.0) setup script so concurrent Rust/C/C++ build trees across multiple projects on the same account VM share one RAM/CPU/PSI scheduler & disk GC while isolating per-project shims, target views, and workdirs. |

**Runtime State & Environment Variables (Never Stored Inside the Skill Repo):**
- `GEMINI_FLEET_STATE_DIR` (default: `~/.cache/gemini-web-fleet`, mode `0700`): stores atomic flock-protected local state (`gemini_backend_sessions.json`, `gemini_backend_state.json`, `resource_cooldowns.json`, `gemini_pool.lock`, `gemini_fleet_state.lock`, and per-project `dispatch_<projName>/` queues).
- `FLEET_ENV_FILE` (default: `~/.env`, mode `0600`): packed per-account Gemini API keys stored as `GOOGLE_GEMINI_API_KEY_0=...`, `GOOGLE_GEMINI_API_KEY_1=...`, ..., `GOOGLE_GEMINI_API_KEY_<n-1>=...` (packed `0..n-1`; indices do NOT need to match Chrome `/u/<K>/` web session indices).
- `AGY_PROFILES_DIR` (default: `~/.agy/profiles`): per-account isolated `HOME` directories (`~/.agy/profiles/gemini<K>`).
- `PI_PROFILES_DIR` (default: `~/.pi/profiles`) & `PI_API_PROFILES_DIR` (default: `~/.pi/api-profiles`): per-account `pi` agent directories (`--agent-dir`) isolating `google-ai-ultra` OAuth sessions from concurrent `google` API-key sessions.
- `COLAB_PROFILES_DIR` (default: `~/.colab/profiles`): per-account isolated Colab login directories (`gcloud/`, `adc.json`, `sessions.json`).
- `GEMINI_PROJECT` (optional): default `--project <projName>` namespace for multi-`agy` cooperative watching and claiming.
- `GEMINI_BROWSER_SESSION` (default: `gemini-pool`): `agent-browser --session` name attached to Chrome.
- `GEMINI_DEFAULT_MODEL` (default: `4 Neon`) and `GEMINI_DEFAULT_EFFORT` (default: `high` → `THINKING_LEVEL_EXTENDED`).
- `GEMINI_CONTINUE_PROMPT` (optional): overrides the default autonomous `Continue` resume prompt.

---

## 0. Mandatory Startup Resource Survey & Priority Dispatch Policy

**EVERY time this skill starts (before launching or dispatching work), ALWAYS run the cross-account survey first:**

```bash
python3 "$FLEET_DIR/fleet_resources.py" survey
# Optional: resolve Google account emails for Colab ADC dirs too:
python3 "$FLEET_DIR/fleet_resources.py" survey --resolve-colab-emails
```

### Bidirectional Setup-Gap Prompting (Mandatory)

`fleet_resources.py survey` reconciles all discovered Ultra accounts across **all five resources** (`web`, `pi-oauth`, `pi-api-key`, `agy`, `colab`) in **both directions**:
- If Chrome Gemini Web UI shows more Ultra accounts than are configured in `pi-oauth`, `pi-api-key`, `agy`, or `colab` (or any 7-day `pi` `google-ai-ultra` OAuth token has expired), **prompt the user immediately** with the exact copy-paste login commands for each missing/expired account.
- Conversely, if `~/.agy/profiles/*`, `~/.pi/profiles/*`, or `~/.colab/profiles/*` has Ultra accounts that are NOT logged into Chrome Gemini Web UI (or another service), **prompt the user** to add those Ultra accounts in Chrome (`gemini.google.com` → profile avatar → *Add another account*) or run the missing service login command.

### Simultaneous Parallel Multi-Lane Policy & Four Separate Credit Pools Per Ultra Account

Each Google AI Ultra account unlocks **four completely separate LLM allowance pools** plus cheap cloud compute via Colab:
1. **Gemini Web UI** (`gemini.google.com`, up to 15 concurrent Task workers / Ultra account): separate Web UI allowance — burns tokens so slowly it is almost impossible to exhaust.
2. **`pi` (3rd-party harness) via OAuth (`google-ai-ultra`):** **$100/month free credit for 12 months** per Ultra account — **completely separate** from BOTH `agy` CLI and Web UI (7-day OAuth renewal).
3. **`pi` via Gemini API Key (`google`):** **ANOTHER free $100/month credit** per account via Google AI Studio (stored packed in `~/.env` as `GOOGLE_GEMINI_API_KEY_0` .. `GOOGLE_GEMINI_API_KEY_<n-1>`).
4. **Commandline `agy` CLI (`~/.agy/profiles/gemini<K>`):** separate Antigravity CLI 5h/weekly allowance.
5. **Google Colab (`~/.colab/profiles/gemini<K>`):** included with Ultra accounts (`~5,000 CU/mo` per account); does NOT run LLM tasks, but offloads CPU- and GPU-intensive (non-PMU) jobs to very cheap cloud VMs.

**Do NOT wait for browser-backed slots to overflow before launching `pi` or `agy`!** Always run **Lane A (Browser Web UI)** AND **Lane B (CLI/API)** simultaneously in parallel:

| Lane | Resource | Quota Pool | Dispatch Rule |
| :--- | :--- | :--- | :--- |
| **Lane A (ALWAYS ON)** | **Gemini Web UI** (`gemini_backend.py`) | Web UI Ultra Task pool (almost impossible to exhaust) | **ALWAYS keep ALL available browser-backed slots saturated** (up to `15` concurrent Task workers per Ultra account). |
| **Lane B — Stage B1 (PARALLEL w/ Lane A)** | **`pi` via Gemini API Key** (`--provider google`, `~/.env` `GOOGLE_GEMINI_API_KEY_<i>`) **+** **`pi` via Google AI Ultra OAuth** (`--provider google-ai-ultra`) | **$100/mo** AI Studio API promo credit **+** **$100/mo × 12mo** 3P Ultra OAuth credit (both independent of Web UI & `agy`) | **Run AT THE SAME TIME as Lane A** across all accounts with API credit and 3P OAuth credit until BOTH pools are exhausted (`--model gemini-4-neon:xhigh`). |
| **Lane B — Stage B2 (PARALLEL w/ Lane A after B1 exhausted)** | **Commandline `agy` CLI** (`~/.agy/profiles/<name>`) | Direct Antigravity CLI 5h/weekly quota | **Automatically switch Lane B here once BOTH `pi` API keys and `pi` 3P OAuth have zero remaining credit**, spawning parallel `agy` worker sessions (1 per distinct account with `> 0%` Gemini quota) **in parallel with Lane A**. (`fleet_resources.py run-agy` enforces this fail-closed unless `--force` is passed.) |
| **Compute Offload (PARALLEL, Non-PMU)** | **Multi-Account Colab `--high-mem` (`hm`) Farm** | Monthly Ultra compute units (`~5,000 CU/mo` per Ultra account) | Offload heavy non-PMU CPU/GPU jobs (builds, test batteries, fuzzing, `llvm-cov`, GPU benchmarks) across up to the max `hm` VMs per Ultra account (typically `5` × `8-core / 50 GB RAM / 226 GB disk` at `0.26 CU/hr`). **NEVER** run `ZED_BENCH_REQUIRE_PMU=1` hardware-PMU scaling on Colab (keep local Core 0 unloaded for PMU!). |

---

## 0.5 Multi-Account Setup & Driving Commands (`agy`, `pi OAuth`, `pi API Key`, `Colab`)

### (1) Multi-Account `agy` CLI via OAuth (Isolated Per-Account `HOME`)

Each account uses its own isolated profile directory `~/.agy/profiles/<name>` (e.g. `gemini0`, `gemini1`, ...) as `HOME`, while sharing `CARGO_HOME`, `RUSTUP_HOME`, `XDG_CACHE_HOME`, `GIT_CONFIG_GLOBAL`, and symlinking `.gemini/skills -> ~/.gemini/skills`. Setting `DISPLAY=""` + `SSH_CLIENT="127.0.0.1 12345 22"` + `SSH_TTY="/dev/pts/0"` (also handled by `~/bin/agy`) prevents `gnome-keyring` unlock dialogs from hanging headless calls. Always pass `--no-server` so parallel accounts never collide on a shared server socket.

```bash
# Sign in a new agy account into its own directory:
python3 "$FLEET_DIR/fleet_resources.py" login agy gemini8

# Check status & live JSON quota (Gemini 5h & weekly remaining %) across all profiles:
python3 "$FLEET_DIR/fleet_resources.py" survey --skip-web --skip-colab

# Run a non-interactive agy worker (Tier 3 — only allowed after pi API & pi OAuth pools are exhausted):
python3 "$FLEET_DIR/fleet_resources.py" run-agy gemini2 --prompt-file /tmp/task.txt --cwd /path/to/repo --model gemini-4-neon-xhigh
```

### (2) Driving `pi` via Google AI Ultra OAuth (`google-ai-ultra`, $100/mo × 12mo Separate 3P Pool)

Each Ultra account gets **$100/month free credit for 12 months** in 3rd-party harnesses like `pi` — completely separate from both the `agy` CLI allowance and the Gemini Web UI allowance! Each account uses its own `--agent-dir ~/.pi/profiles/<name>` (`auth.json` + `models-store.json`). Google's 3P Ultra OAuth session expires every **7 days** (`fleet_resources.py survey` checks readiness via `pi --agent-dir <dir> auth check --provider google-ai-ultra --json` and flags expired logins). Models include `gemini-4-neon:xhigh`, `gemini-4-carbon:high`, `gemini-4-hydrogen:xhigh`, and `gemini-3.5-flash-lite:high`.

```bash
# Sign in a Google AI Ultra account for pi OAuth (creates ~/.pi/profiles/<name>/auth.json):
python3 "$FLEET_DIR/fleet_resources.py" login pi-oauth gemini8
# Equivalent direct command:
pi --agent-dir "$HOME/.pi/profiles/gemini8" auth login google-ai-ultra

# Drive a non-interactive pi OAuth coding session (runs AT THE SAME TIME in parallel with Web UI):
python3 "$FLEET_DIR/fleet_resources.py" run-pi gemini0 --mode oauth --prompt-file /tmp/task.txt --cwd /path/to/repo --model gemini-4-neon:xhigh
```

### (3) Driving `pi` via Gemini API Key (`google` Provider — Another Free $100/mo AI Studio Credit!)

**How to unlock the extra $100/month free API credit per Ultra account:**
1. Sign up on **Google AI Studio** (`https://aistudio.google.com`) with the Google AI Ultra account.
2. Add a Cloud Billing account and fund it with a **non-recurring $5**.
3. **Link** the billing account to a **new API key**.
4. Accept the AI Studio UI promo popup granting **another free $100/month credit** via that API key.
5. **Where to store the keys:** Put them in **`~/.env`** (`chmod 600 ~/.env`, NEVER committed or printed!) as **packed** environment variables `GOOGLE_GEMINI_API_KEY_0`, `GOOGLE_GEMINI_API_KEY_1`, ..., `GOOGLE_GEMINI_API_KEY_<n-1>` (packed `0..(n-1)`; these indices do **not** need to match Chrome `/u/<K>/` web session indices):
   ```bash
   # ~/.env (chmod 600 ~/.env)
   GOOGLE_GEMINI_API_KEY_0=AIza...
   GOOGLE_GEMINI_API_KEY_1=AIza...
   # ... through GOOGLE_GEMINI_API_KEY_<n-1>
   ```

`fleet_resources.py` auto-discovers all packed `GOOGLE_GEMINI_API_KEY_<i>` entries in `~/.env` (never printing key values!), resolves the secret ephemerally into the child `pi` subprocess's `GEMINI_API_KEY` env var, and isolates each API session under `--agent-dir ~/.pi/api-profiles/api<i>` so API sessions run concurrently alongside `pi` OAuth sessions and Web UI slots with zero contention:

```bash
# Drive a non-interactive pi Gemini API-key session using packed slot api0 (= GOOGLE_GEMINI_API_KEY_0 in ~/.env):
python3 "$FLEET_DIR/fleet_resources.py" run-pi api0 --mode api-key --prompt-file /tmp/task.txt --cwd /path/to/repo --model gemini-4-neon:xhigh
```

### (4) Multi-Account Google Colab Offload (`--high-mem` Farm, Non-PMU Compute Only — Full Zero-Standby `/colab-offload` Protocol)

Each Ultra account gets its own completely separate Colab login directory `~/.colab/profiles/<name>/` containing:
- `gcloud/` (`CLOUDSDK_CONFIG=~/.colab/profiles/<name>/gcloud`)
- `adc.json` -> `gcloud/application_default_credentials.json` (`GOOGLE_APPLICATION_CREDENTIALS`)
- `sessions.json` (`colab --auth=adc --config ~/.colab/profiles/<name>/sessions.json`)

**CRITICAL — STRICT ZERO-STANDBY BILLING RULE & AUTOMATIC 15s REAPER TIMER:**
- **NEVER keep Colab VMs on standby when not actively running a job!** Colab bills per **live VM** continuously whether busy or idle (even an 8-core `hm` VM burns `0.26 CU/hr` idle, an L4 `1.94 CU/hr`, an A100 `6.73 CU/hr`), and Colab itself does **not** delete an idle VM for ~45 minutes. Zero shapes are kept on standby (`POOL_KEEP=""` — even `hm` and `std` MUST be torn down immediately once idle!).
- **`colab usage` balance lags by many minutes:** Never estimate single-job cost from `colab usage` before/after deltas; compute `rate_table × VM_lifetime` instead.
- **Three layers of automatic teardown (zero manual intervention needed):**
  1. **Immediate post-`exec` teardown (default):** `fleet_resources.py colab exec` **automatically runs `colab stop -s <session>` the instant the command finishes or times out** (matching `colab run`). Pass `--keep` ONLY when chaining another command onto that exact VM within `< 60s`, and ALWAYS call `fleet_resources.py colab reap --push-panel` immediately when the batch finishes.
  2. **Dedicated 15s background auto-reaper timer (modeled on `colab-offload.md`'s `reaper.sh`, upgraded to zero-standby across ALL accounts + default `~/.config/colab-cli`):**
     - `fleet_resources.py colab reaper-start --idle-secs 60 --interval 15` spawns ONE singleton PID-guarded background timer daemon (`~/.cache/gemini-web-fleet/colab_reaper.pid`, log `colab_reaper.log`) that polls every **`15s`** across **every** `~/.colab/profiles/*` AND default `~/.config/colab-cli/sessions.json`.
     - `colab provision` and `colab exec --keep` **automatically arm `reaper-start`** before any VM can sit idle, so it is impossible to leave an unguarded Colab VM billing.
     - Tracks true per-VM activity in `~/.cache/gemini-web-fleet/colab_activity.json`, cross-checks live local `colab exec` PIDs (`load_active_workers()` + OS `ps` scan) — NEVER trusting stale `sessions.json` `running: true` from a dropped connection — and stops EVERY non-busy VM of **any** shape (`hm`, `std`, `T4`, `L4`, `A100`, `V5E1`, `V6E1`) idle `>= 60s`, refreshing the Fleet Control Panel automatically.
     - Always verify `colab --auth=adc sessions` across profiles (or `fleet_resources.py colab reap --push-panel`) when a work session ends so `0` VMs remain running (`0.00 CU/hr`, shown as `(off)` in the Fleet Control Panel).
  3. **Watch-daemon backstop:** `gemini_backend.py watch --daemon` also runs `fleet_resources.py colab reap --idle-secs 60 --push-panel` every **`30s`** (configurable via `--reap-idle-colab-secs 60`).
- **On `Allocation refused (precondition failed)`:** Limits are unpublished and vary dynamically (e.g., 8 mixed VMs can hit a total-VM cap below the 5-hm per-shape measurement). Immediately run `fleet_resources.py colab reap --idle-secs 60`, retry every 15s, or spill to the next Ultra account.

**Measured VM Shapes, Costs & Per-Account Limits (from `colab-offload.md`):**
| Shape (`colab new` flags) | Cores | RAM | Disk | Cost (CU/hr) | CU / core-hr | Typical Limit / Ultra Acct | Notes |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| Standard CPU *(none)* | 2 | 12 GB | 226 GB | `0.08` | `0.040` | ~5 | **Avoid for cold builds:** ~4.6× slower cold Rust build (`62–65 min` vs `14 min` on `hm`) → costs **~40% MORE CUs** than `hm`! |
| **High-Mem CPU (`--high-mem`)** | **8** | **50 GB** | **226 GB** | **`0.26`** | **`0.033`** | **~5** | **Default workhorse** (AMD EPYC 7B12; best value per core & GB; boots in 3–5s; use for builds, tests, fuzzing, `llvm-cov`) |
| T4 (`--gpu T4`) / T4-hm | 2 / 8 | 12 / 50 GB | 226 GB | `1.15` / `1.57` | `0.58` / `0.20` | ~3 / ~3 | CUDA GPU work only |
| L4 (`--gpu L4`) | 12 | 52 GB | 226 GB | `1.94` | `0.16` | ~3 | Best GPU-host CPU count/CU; overflow CPU when `hm` limit is full |
| TPU v5e-1 (`--tpu V5E1`) | 24 | 47 GB | 226 GB | `3.09` | `0.13` | ~2 | High-core host CPU overflow (exact flag `V5E1`, NOT `v5e1`) |
| TPU v6e-1 (`--tpu V6E1`) | 44 | 172 GB | 226 GB | `5.09` | `0.12` | — | AMD EPYC 9B14; ~6 min to provision — keep out of quick pools |
| A100 / A100-hm (`--gpu A100`) | 12 | 83 / 167 GB | 226 GB | `6.73` / `8.88` | `0.56` / `0.74` | — | Heavy GPU only. **TRAP:** misspelled `--gpu` silently allocates an A100 — verify shape with `colab sessions` after `new`! |
| G4, H100 | — | — | — | — | — | — | Returns `Service Unavailable` |

- **Budget planning:** Monthly Ultra CU balances (~2,500–5,000 CU/mo per account) expire on the monthly cycle date (`target_rate = units_left / hours_left`). Never rent GPU/TPU shapes for CPU work unless `hm` limits are saturated and monthly CUs would otherwise expire unspent.
- **Ignore harmless `gcloud` quota-project warning:** During `fleet_resources.py login colab <profile>`, ignore `WARNING: Cannot find a quota project to add to ADC` and do **NOT** run `gcloud auth application-default set-quota-project` — Colab uses the consumer `colaboratory` OAuth scope directly. A `401`/`403` means a missing scope; rerun `login colab <profile>` with all four scopes (`openid`, `cloud-platform`, `userinfo.email`, `colaboratory`).

**Reliable Detached Long-Job Protocol (from `colab-offload.md §§4, 6, 9`):**
- **NEVER run `ZED_BENCH_REQUIRE_PMU=1` hardware-PMU benchmarks on Colab** (cloud containers have no hardware PMU driver; `fleet_resources.py colab exec` refuses them fail-closed). Always run hardware-PMU scaling on local unloaded Core 0, and never compare instruction counts taken on a VM (software/DynamoRIO) with local hardware PMU counts.
- **Why detached jobs matter (`> 60s`):** `colab exec --timeout S` counts seconds *without output* (default `30s`), IPython `%%bash` buffers until exit, and connections can drop mid-call (`RuntimeError: Connection was lost`). Always wrap every `colab` call in local `timeout -k 5 <S+10>` AND either stream line-by-line via Python `subprocess.Popen` (`fleet_resources.py colab exec` does this automatically) OR run long jobs detached:
  1. **Pack source cleanly:** `git ls-files -z -co --exclude-standard | tar --null -T - -czf src.tgz` (fail closed if empty / non-git `git archive` snapshot!). Also save `tracked.lst` (`git ls-files -z`, skipping deleted paths) so inside the VM `git init && git add -f --pathspec-from-file=tracked.lst --pathspec-file-nul` tracks ONLY tracked files (never untracked scratch!). Upload with 3× retry (10s backoff) and empty local `.tgz` after upload (`: > src.tgz`) so `/tmp` quota (`EDQUOT`) never fills.
  2. **Clear previous job & confirm:** Kill by **session** (`p=$(cat /content/job/pgid); [[ $p =~ ^[0-9]+$ ]] && [ "$p" -gt 1 ] && pkill -s "$p"` — NEVER `kill -- -$p` because `timeout` creates a child process group, and NEVER `pkill -s 0` or `p <= 1`!), delete `/content/job` with literal `rm -rf --one-file-system --preserve-root=all /content/job`, and confirm via split-string `echo "CLEA""RED"` (3× retry).
  3. **Launch detached & confirm:** `setsid nohup bash /content/job/run.sh "$TOKEN" > /content/job/run.log 2>&1 & echo $! > /content/job/pgid` (guarded by `[ -s pgid ] ||`), confirmed in a separate call via split-string `echo "LAUNCH""ED"` (3× retry). Remember: `colab exec` takes code on stdin or `-f`, NEVER as a positional arg, and in `printf '%%%%bash\n...'` every literal `%` must be doubled!
  4. **Poll with unique per-job token, CPU-aware stall detection, and vanished-VM detection:** Poll every 20s emitting split-string `"JOB""DONE"`, `"RUN""NING ${bytes} ${cpu_secs}"` (summing `ps -s "$p" -o times=` so long silent compiles count as active!), or `"JOB""DEAD"`. Immediately abort with exit 5 if output matches `Session '[^']*' (not found|appears to be lost)` (never poll a vanished VM forever!). Enforce both `JOB_LIMIT` and `JOB_STALL` (`1800s`).
  5. **Pack `out.tgz` before touching `DONE-$TOKEN`**, download, unpack, empty `: > out.tgz`, kill session, and **immediately `colab stop -s <session>`** (zero standby!).
- **Incremental build hygiene (when chaining back-to-back jobs on one VM before tearing down):**
  - Never build inside a freshly unpacked tarball (`tar` restores old mtimes → Cargo reuses stale objects from another checkout!). Sync into `/content/src` via **`rsync -rlpc --delete`** (checksum comparison, **NO `-t`**).
  - Use `CARGO_TARGET_DIR=/content/target`, `CARGO_BUILD_JOBS=$(nproc)`, and on `>= 8` cores `RUSTFLAGS="-Zunstable-options --jobs-frontend=8"` (~14% faster cold Rust builds).
  - **Dylib collision recovery:** If multi-feature builds fail with `cannot satisfy dependencies so 'std' only shows up once`, ensure `/content/target/CACHEDIR.TAG` exists (`Signature: 8a477f597d28d172789f06886806bc55`), run `cargo clean --target-dir /content/target` once (or isolate `!` commands in `/content/target-pd` with `-C prefer-dynamic` + rpaths).
  - **OOM thread-halving backoff:** Start heavy tests at `--test-threads=8`, halving (`4 -> 2 -> 1`) on `SIGKILL`/`signal: 9`/`memory allocation of .* failed`/`SIGABRT` (never retry `exit 124` timeout!). Cap individual test pieces at `timeout 60`.

**Colab VM Container Environment & Hard-Won Gotchas (from `colab-offload.md §§3, 7, 9`):**
- **Installed vs. Missing:** Ubuntu 24.04 root container (226 GB `/` & `/content`, open internet, `gcc`/`git`/`curl`/`apt-get`/`python3.13`), **NO** Rust (`curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal`, ~17s), **NO** `/usr/bin/time`, **NO** `ld.lld` (some TPU VMs lack `ld` too → install `gcc binutils lld time gawk`), **`awk` is `mawk`** (silently rejects GNU awk `match()` 3rd arg / `gensub` / `PROCINFO` → install `gawk`!).
- **Ubuntu LLD `.comment` string:** Writes `Linker: Ubuntu LLD 18.1.3` (not `Linker: LLD ...`); linker checks must allow a vendor prefix word.
- **Kernel/Container Limits:** Docker container with `SYS_PTRACE`+`SYS_ADMIN`, NO `NET_ADMIN`, NO user systemd bus (`systemd-run --user` fails), NO `ping`, `/sys/fs/cgroup` & `/proc/sys` read-only.
  - **`O_TMPFILE` on overlayfs `/tmp` fails with `EOPNOTSUPP`** → fall back to `memfd_create`.
  - **`vm.overcommit_memory = 1`:** Kernel grants impossible allocations and OOM-kills silently at ~52 GB → guard against `MemTotal + SwapTotal`.
  - **`perf`:** Never call `command -v perf`; call `/usr/lib/linux-tools/*/perf` directly, and unset `ZED_METER_DRRUN`/`ZED_METER_ICOUNT` when profiling natively.
  - **DynamoRIO software icount:** Requires `--exact` AND `--nocapture`; fail any benchmark run if `out/icount.log` exists or output lacks `instr=` (proving processor-time fallback!). `valgrind --tool=callgrind` conflicts with a 64 TiB meter reservation.
  - **Unhealthy VMs (`ptrace: Operation not permitted`):** Verify `gdb --batch -ex run --args /bin/true` if running debugger tests (read-only `/proc/sys` prevents lowering `ptrace_scope`).
  - **Rootless `podman`:** Fails as root; works under a non-root user with `mknod -m 666 /dev/net/tun c 10 200` and `cgroup_manager = "cgroupfs"`, `pidns = "host"`, `default_sysctls = []`.
- **Safe Local Scripting & Privacy Rules:**
  - **Scrub ALL `colab` CLI output/logs (`scrub_colab_output`):** Strip lines containing `@` (account emails) and replace URLs with `<url removed>` (failed upload URLs contain runtime-proxy tokens!). Never print, upload, or commit `~/.config/colab-cli/sessions.json` or `~/.colab/profiles/*/sessions.json`, and never put credentials/tokens/emails inside uploaded tarballs or job scripts.
  - **Updating running scripts:** ALWAYS write `script.new` then atomic **`mv script.new script`** — NEVER `cp` in-place (corrupts running bash processes mid-read!).
  - **Process waiting:** NEVER use `pgrep -f <name>` (matches itself → infinite wait!); use recorded PIDs, output marker files, or bracketed `pgrep -f '[j]ob.sh'`. When detaching from hooks blocking `/dev`, close stdin with `0<&-`.

```bash
# Log into Colab once per Ultra account (isolated gcloud + ADC + sessions dir):
python3 "$FLEET_DIR/fleet_resources.py" login colab gemini7

# Start / inspect / stop the mandatory 15s zero-standby Colab auto-reaper timer (reaps ALL idle VMs >= 60s across all profiles + default):
python3 "$FLEET_DIR/fleet_resources.py" colab reaper-start --idle-secs 60 --interval 15
python3 "$FLEET_DIR/fleet_resources.py" colab reaper-status
python3 "$FLEET_DIR/fleet_resources.py" colab reaper-stop

# Check compute unit balances, reaper status & active VMs across ALL Ultra Colab accounts:
python3 "$FLEET_DIR/fleet_resources.py" colab status

# Provision up to N high-mem VMs spread across Ultra accounts (automatically arms the 15s auto-reaper timer!):
python3 "$FLEET_DIR/fleet_resources.py" colab provision --count 4 --max-hm-per-acct 5

# Run a non-PMU job (auto-stops VM immediately on exit so 0 CU/hr is billed after completion; refuses ZED_BENCH_REQUIRE_PMU=1!):
python3 "$FLEET_DIR/fleet_resources.py" colab exec --profile gemini0 --session hm_gemini0_1 --cmd "nproc; free -g"

# Immediately stop & tear down ALL idle Colab VMs across all profiles + default and refresh the dashboard:
python3 "$FLEET_DIR/fleet_resources.py" colab reap --push-panel

# Or reap VMs idle >= 60s (never interrupting a live local colab exec PID):
python3 "$FLEET_DIR/fleet_resources.py" colab reap --idle-secs 60 --push-panel
```

### Priority-Ordered Batch Dispatch

```bash
# Preview assignments (Tier 1 Web UI -> Tier 2A/2B pi API + pi OAuth -> Tier 3 agy fallback):
python3 "$FLEET_DIR/fleet_resources.py" dispatch --jobs /tmp/jobs.json --project zed --dry-run

# Execute batch dispatch strictly obeying the priority policy:
python3 "$FLEET_DIR/fleet_resources.py" dispatch --jobs /tmp/jobs.json --project zed --max-parallel 8
```

---

## 1. Prerequisites & Safe Chrome Remote Debugging

### Install `agent-browser`

```bash
command -v agent-browser || npm install -g agent-browser
agent-browser --version
```

### Attach to a Running Chrome (Never Launch a Fresh Profile or Clone `Default`)

- **Never** launch `--profile /tmp/new-profile`: Google Sign-In rejects automated Chromium profiles (*"This browser or app may not be secure"*).
- **Never** pass `--profile Default`: recursively copies multi-GB `~/.config/google-chrome/Default` into `/tmp`, causing timeouts and credential duplication.
- **Enable Remote Debugging without restarting Chrome (Chrome 144+):**
  1. Open `chrome://inspect/#remote-debugging` in your signed-in Chrome and check **"Allow remote debugging for this browser instance"** (creates `~/.config/google-chrome/DevToolsActivePort`).
  2. Connect **once** with `agent-browser --session gemini-pool --auto-connect` and click **Allow** on Chrome's desktop permission dialog within 20s.
  3. **CRITICAL — NEVER run `--auto-connect`, bare `agent-browser` without `--session`, or a second raw CDP WebSocket once `gemini-pool` is connected!** Doing so opens a new CDP socket and triggers unsolicited **"Allow remote debugging?"** dialogs in unrelated Chrome windows. Always reuse `agent-browser --session gemini-pool ...` exclusively.
  4. Instruct the user to disable **"Show downloads when they're done"** at `chrome://settings/downloads` so Chrome's download bubble never steals focus.
- **Alternative (dedicated Chrome profile):** `google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.chrome-dev" &` then `--cdp 9222`.

> **Security note:** Never log cookies, `SNlM0e` XSRF tokens, or diagnostic HAR contents to disk or stdout. Uncheck remote debugging at `chrome://inspect/#remote-debugging` when finished.

---

## 2. Direct-to-Server Backend Protocol (All Accounts From One Tab)

### Why the Native Gemini Web UI Fails (Root Cause)

Gemini Web (`boq_gemini-web-uiserver`) pairs an Angular shell (`<chat-app-orchestrator>`) with React/Relay islands streaming over `geminiweb-pa.clients6.google.com/v1/executeGraphqlStream?VER=8` and `signaler-pa.clients6.google.com/punctual/multi-watch/channel?VER=8`. Under background tab throttling or brief network jitter, client-side WebChannel timeouts trigger false `"An error occurred / Try again"` banners while Google's backend VM keeps running cleanly, or strand hydrated `candState=[1]` turns without a Stop button (`BidiResqueRecovery` disables reconnect on any `toolProcessingState`). Long sessions also keep 7,000+ unvirtualized DOM nodes mounted with per-chunk $\mathcal{O}(n^2)$ transcript recomputation.

### Authoritative Same-Origin Endpoints (`https://gemini.google.com`)

From **one single tab** on `https://gemini.google.com`, same-origin `fetch(..., { credentials: "include", redirect: "manual" })` controls **every** logged-in `/u/<K>/` account and **every** conversation (even if no other Gemini tabs are open!):

| Operation | Exact Endpoint / RPC | Payload / Parameters | Output & Behavior |
| :--- | :--- | :--- | :--- |
| **1. Account Discovery, Plan Tier, Quota % & Reset Times** | `GET /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`UsagePageRefetchQuery`) | `query_signature=2/yV6ogJH305BmDAuEcd/qMMe5cm2NO9iZW2ahPv/ynt0=` and `variables={"includeUsageLimits":true,"g1Request":{},"workspaceRequest":{}}` (**zero XSRF needed!**) | Returns `viewer.status.accountAttributes.isDasherAccount` (Workspace vs consumer), `subscriptionTier` (`TIER2` = AI Ultra, `TIER1` = AI Pro), and `pools[]` (`GXU_FIVE_HOURLY`, `GXU_WEEKLY`, `BOUNDED_CAP_DAILY`) with exact `percentageUsed`, `remainingCredits`, and `gxu.windowRefreshesAt`. Probe `K = 0..15` (`450ms` spacing) and **stop automatically when `/u/<K>/` matches `/u/0/`'s pool fingerprint** (Google's out-of-range alias fallback). |
| **2. Per-Account XSRF Context (Cached 4h)** | `GET /u/<K>/app` (`redirect: "manual"`, cached 4h in `sessionStorage` under `__zedAcctCtxCache_v1`; `u/0` reads `window.WIZ_global_data` directly) | Regex-extract `SNlM0e` (`at`), `cfb2h` (`bl`), `FdrFJe` (`f.sid`), `oPEP7c` (email), `W3Yyqf` (Gaia ID) in memory (never log tokens!) | Refreshed lazily on HTTP `400`/`401`/`403` only — eliminates repeated HTML page fetches that trigger `/sorry/index`. |
| **3. Authoritative Turn State, Live Steps, Final Output & `.zip` URLs** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=hNvQHb` (`/BardFrontendService.ListConversationTurns`) | `["c_<convId>", 1, null, 1, [0], [4], null, 1]` | `cand[8]` = **`[1]`** (working/zombie) vs **`[2]`** (done/idle/approval/resume); `cand[37][1]` = live thinking steps (`stepCount`, `lastStep`); `cand[1][0]` = response text; regex `https://contribution\.usercontent\.google\.com/download[^"\\]+` = direct artifact download URLs. |
| **4. Direct Cross-Account `.zip` Download** | `GET <dlUrl>&authuser=<K>` (`credentials: "include"`) | Append `&authuser=<K>` to the download URL from `hNvQHb` | Fetches raw `.zip` bytes across **any** account `0..K` with zero `_blank` tabs, zero Chrome Download Manager popups, and zero focus steal. |
| **5. Instant Backend Zombie Abort** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=NkpXw` (`/BardFrontendService.AbortGeneration`) | `[["c_<convId>", "r_<respId>"], [""]]` | Immediately flips wedged/zombie backend turns from `candState=[1]` → `[2]` (`200 OK`) — zero page refresh and zero Stop-button race. |
| **6. Enumerate Conversations** | `POST /u/<K>/_/BardChatUi/data/batchexecute?rpcids=MaZiqc` (`/BardFrontendService.ListConversations`) | `[<limit>, null, [0, null, 1]]` | Lists recent `(convId, title, tsSec)` per account even with zero chat tabs open. |
| **7. Zero-Tab Task Submission, Resumes, New Workers & Safe Approvals (`4 Neon High`)** | `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeSubscription` (`graphqlSubscriptionChatTransportSubscription`, auto-discovered by operation name from live `gstatic.com` chunks) | Headers: `X-Framework-XSRF-Token` (from `GET /u/<K>/_/BardChatUi/graphql/xsrfToken`, plain text) + **`x-goog-ext-525001261-bin`** (wire-format Protobuf `BardApplicationMetadata`: field `15=3` `MODE_CATEGORY_PRO` / `4 Neon`, field `16=2` `THINKING_LEVEL_EXTENDED` / `High`). Body: `{ querySignature, variables: { input: { request: { interfaceLocale: { languageCode: "en" }, enableTokenStreaming: true, disableQuiz: false, clientCapabilities: ["AST", "SIMPLIFIED_CONVERSATION_TURN_CONTRACT", "MULTI_MODE_PICKER", "UPDATE_ACTION_ROW_OPTIONS", "REMY_CONFIRMATION_BOOKING_CARD"], requestedModeCategory: "MODE_CATEGORY_PRO", requestedThinkingLevel: "THINKING_LEVEL_EXTENDED", smartModelSelectionEnabled: false, isFirstRequestAfterManualPickerOverride: true, userSelectedFeatureMode: "FEATURE_MODE_REMY", isAgentChat: true, query: { text }, conversationContinuationIdentifiers?: { conversationId: "c_<cid>" }, isConfirmationResponse?: true } } } }` | Starts a new Task (`convId` omitted → returned in `ROUTED` chunk), resumes an existing Task, or approves a safe `remyConfirmationCard` (`"Allow"`) with **zero tab navigation, zero DOM clicks, zero popups, and zero minified JS symbols**. Wait cleanly for `GOAL_STATUS_RUNNING` / `modelThoughtSummary` (~3–10s, capped at 17s < 25s CDP limit) before calling `reader.cancel()`. **CRITICAL:** Always set `THINKING_LEVEL_EXTENDED` (`2` → server-verified `"4 Neon High"`): the Web UI hides Thinking level in Task mode (defaulting every UI Task turn to `THINKING_LEVEL_STANDARD` = Low!), AND sending `THINKING_LEVEL_DEEP_THINK` (`3`) on `4 Neon` is silently downgraded by Google's server to `THINKING_LEVEL_STANDARD` (Low)! |
| **8. Effort Verification & Approval Card Inspection** | `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`SavedConversationPageQuery`) | `{ querySignature, variables: { conversationId: "c_<cid>" } }` + `X-Framework-XSRF-Token` | Returns latest turn's server-recorded `response.modelAttributionName` (`"4 Neon High"`), `response.resolvedModeCategory`, `response.thinkingLevel` (`"THINKING_LEVEL_EXTENDED"`), and `remyConfirmationCard` (`headerText`, `bodyText`, `groupedPrimaryActions[].action.userQuery`) so approvals are safety-checked (always refusing Drive/Workspace/Gmail/Calendar/Keep/Tasks/YouTube connectors) before sending `"Allow"`. |
| **9. Account Default Model & Thinking Preference** | `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`useModelPreferenceMutationMutation`) | `{ querySignature, variables: { input: { lastSelectedModeIdOnWeb: "797f3d0293f288ad", lastSelectedModeCategoryOnWeb: "MODE_CATEGORY_PRO", lastSelectedThinkingLevelOnWeb: "THINKING_LEVEL_EXTENDED" } } }` | Updates the account's persisted default model & thinking level cleanly via GraphQL (`updateResult: "SUCCESS"`). |
| **10. Close / Delete Conversation (Release Worker Slot)** | `POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeQuery` (`useDeleteConversationMutation`, sig `2/tdJ4zFa8opZfTfpdLPEa9x9Vwqp+aFSZ7H8xsdLhj84=`, auto-healed by op name) | `{ querySignature, variables: { request: { conversationId: "c_<cid>" } } }` + `X-Framework-XSRF-Token` | Permanently deletes a finished conversation on Google's backend (`deleteConversation._isPresent: true`) with zero tabs/DOM clicks so the worker slot becomes unnamed (`convId: null, project: null`) and immediately reclaimable by any `agy` instance. |

### Rate-Limit, Anti-CAPTCHA & Anti-Bot Integrity Rules (ABSOLUTE)

1. **NEVER reverse-engineer, forge, spoof, compute, or bypass `botguardResponse`/`Waa` attestation or CAPTCHAs (`/sorry/index`).**
2. **Fail-closed on every `fetch`:** Pass `{ redirect: "manual" }` on **every** `executeQuery`, `batchexecute`, and `/u/<K>/app` fetch. On the very first `resp.type === "opaqueredirect"` (`SORRY_REDIRECT`) or `resp.status === 429` (`HTTP_429`), **halt all polling immediately** and hand the challenge URL to the human user. Never issue redundant `GET /u/0/app` HTML liveness probes.
3. **Round-robin gentle pacing & chunking:**
   - Interleave `hNvQHb` polls **round-robin across accounts** (`u0[0], u1[0], ..., u8[0], u0[1], ...`), spaced `1600–1800ms` apart (`interval = 150–180s`), skipping already-acked `IDLE` sessions 3 of every 4 watcher cycles.
   - Chunk `agent-browser eval` scans into `<= 6`-item batches so no single `eval` ever approaches `agent-browser`'s ~25s CDP timeout.
   - Enforce **`>= 60s` per-account cooldown** on all interactive actions (prompt submission, approvals, new-session creation), interleaved round-robin across accounts.
4. **Shared-VM Hardware Limits (RAM, Disk & Concurrent Workers) + Mr. Boxington (`mbx`) Protocol:**
   - **Hard Per-Account Concurrency Limit:** Google enforces a strict server-side ceiling of **`15` concurrent running Tasks per account** (`"You have too many tasks running (limit: 15). Please wait for some to complete before starting a new one."`). Every `candState == [1]` turn (`WORKING` + un-aborted `ZOMBIE`) counts against the 15-task limit, and every paused `DONE_APPROVAL` turn claims a slot immediately upon approval. Both `gemini_backend.py new-worker` and the Fleet Panel's `+ worker` button enforce `MAX_WORKERS_PER_ACCOUNT = 15` (`120` max across 8 accounts).
   - **Shared-VM RAM Limit (`~7.8 GiB` total, `0 B` swap — shared across all 15 workers on the same account `u<K>`):**
     - All sessions under one Google account (`u/0`, `u/1`, ...) execute inside **ONE shared microVM** with `~7.8 GiB` RAM and `0 B` swap. Uncoordinated parallel `cargo` builds easily spawn 40–79 concurrent `rustc`s (`~1.0–1.5 GiB` peak RSS each) and trigger immediate kernel OOM-kills (`SIGKILL` / exit 137) and `ZOMBIE` stalls.
     - Always source `scripts/sandbox_mbx_env.sh` (`ZedPL/zedc`), which runs **Mr. Boxington (`mbx` v2.2.0)** with a machine-wide Unix-socket CPU/RAM/Linux-PSI scheduler capped at **`MBX_SCHEDULER_MEMORY=3.5GiB`** and **`MBX_SCHEDULER_CPUS=2`** (`CARGO_INCREMENTAL=0`, `DEBUG=0`, `CGU=64/16`, `RUSTFLAGS='-C link-arg=-fuse-ld=lld -C link-arg=-Wl,--threads=1'`, `ZED_AOT_RT_LOW_MEM=1`), wrapping heavy `zedc check` calls with `zed_reserve_run 2GiB ...`.
   - **Shared-VM Disk & Inode Limit (`4.0 GiB` `/` & `/tmp` overlay + `20.0 GiB` XFS `/working_dir` `/dev/vdb` with ONLY `~470,976` inodes — shared across all 15 workers on the same account `u<K>`):**
     - All sibling checkouts on one account share BOTH the `4.0 GiB` `/` overlay (where `$HOME/.cargo` and `/tmp` live by default!) AND the `20.0 GiB` XFS `/working_dir` volume (`~470,976` total inodes). Four verified failure modes cause `ENOSPC`/`SIGBUS`:
       1. **`4.0 GiB` `/` + `/tmp` overlay exhaustion:** Default `~/.cargo/registry` + `/tmp` rustc/lld/zed temp spills fill the 4 GiB `/` overlay.
       2. **Orphaned `c_<deletedConvId>` conversation directories (`~10–16 GiB` AND `~350,000+` inodes per VM!):** Google's Gemini VM persists `/working_dir/c_<convId>/` on `/dev/vdb` **even after `useDeleteConversationMutation` deletes the conversation**! Each historical `ZedPL/zedc` checkout retains `~508 MiB` and **`~13,500` inodes** — 30+ completed tasks exhaust BOTH 20 GiB AND all 470,976 inodes!
       3. **`cargo doc` HTML & `build/cov` inode/disk bombs:** `cargo doc --workspace` writes `~40,000–60,000` tiny HTML files into `build/cargo/doc/`, and `cargo llvm-cov` writes `4–6 GiB` into `build/cov/` outside `mbx` hardlink deduplication.
       4. **Per-checkout un-stripped `build/cargo` / legacy `.zed_shared_target` (`2+ GiB`):** Un-stripped Rust integration test binaries (`~430 MiB` each with debuginfo), full-history `.git` packs (~400 MiB × 15 workers), and legacy pre-`mbx` `.zed_shared_target*` directories rapidly exhaust remaining headroom.
     - **Permanent fix baked into `sandbox_mbx_env.sh` + automatic `gemini_backend.py watch` `BACKEND_AUTO_JANITOR` (ALWAYS `source scripts/sandbox_mbx_env.sh` — NEVER manually set `CARGO_TARGET_DIR=$PWD/build/cargo`!):**
       - Relocates `CARGO_HOME=/working_dir/.cargo` and `TMPDIR=/working_dir/.tmp` off the 4 GiB `/` overlay onto `/working_dir`.
       - Enables `CARGO_PROFILE_{DEV,TEST,BENCH_TEST,RELEASE}_DEBUG=0` and `CARGO_PROFILE_{DEV,TEST,BENCH_TEST}_STRIP=debuginfo` (~10x smaller test binaries: `~430 MiB -> ~35–50 MiB`).
       - Enforces **`MBX_GC_AUTO=true`**, **`MBX_GC_MAX_TOTAL_SIZE=2GiB`**, **`MBX_GC_MIN_FREE_SIZE=7GiB`**, **`MBX_GC_INTERVAL=30s`**, **`MBX_RESTORE_HARDLINK=true`**, **`MBX_STORE_HARDLINK=true`**, **`MBX_SHARE_WORKSPACE_ROOT=true`**, and **`MBX_TARGET_MAX_EXECUTABLE_BUILDS=1`** (`unset CARGO_TARGET_DIR`).
       - `mbx_disk_guard` automatically purges legacy `.zed_shared_target*`/`.shared_target*`, redundant `.cargo/registry/cache/*.crate` tarballs (>60m), stale `build/cargo/doc`, `target/doc`, `build/cov`, `target/llvm-cov-target`, `target/debug/incremental`, and `*.profraw` across `${PWD}` and all `/working_dir/c_*` sibling trees (>10m), reaps orphaned `/working_dir/c_<deadConvId>` dirs whenever a fresh (<2h) multi-project `/working_dir/.mbx/live_allowlist.txt` exists (and no live `/proc/*/cwd` or recent <15m mtime touches them), triggers `mbx gc` (`1.5GiB` max / `8GiB` min free floor) whenever free space `< 8 GiB` **OR** free inodes `< 150,000` (`df -Pi`), and auto-spawns ONE single-instance `flock` background watchdog (`/working_dir/.mbx/bin/vm-disk-watchdog.sh`, 90s loop) per shared VM so bytes and inodes stay continuously low even under 15 concurrent workers.
       - **Proactive Post-Deliverable Cleanup (NEVER Wait for `ENOSPC`!):**
         - Workers use **`git clone --depth 50`** (not full history), delete `build/cargo/doc` immediately after `cargo doc`, delete `build/cov` immediately after `cargo llvm-cov`, and **immediately remove & prune every temporary/detached git worktree** (`git worktree remove --force <wt> && git worktree prune`) as soon as it is no longer needed (e.g., right after forward/reverse `git apply --check`).
         - Every prompt MUST explicitly declare whether the session is **one-off** (default) or **reusable** (`--keep-build`):
           - **One-off sessions (default):** Right AFTER creating & verifying the downloadable `.zip` outside the repo directory, the worker MUST delete ALL resources it no longer needs — unused git worktrees (`git worktree prune`), build trees (`build/`, `target/`, `build/cov`, `build/cargo/doc`, `*.profraw`), temp verification scratch, AND the one-off checkout itself (`mbx_cleanup_after_zip "$REPO_DIR"` / `zed_cleanup_repo_after_zip "$REPO_DIR"`) — keeping **ONLY** the shared Mr. Boxington cache (`/working_dir/.mbx`) if using Rust (and leaving `~0 MiB` / `~0` inodes for non-Rust jobs).
           - **Reusable sessions (ONLY when the orchestrator explicitly wants to send follow-up tasks to the same session):** Instruct the worker to keep the checkout & warm `mbx`-backed build tree in place (`mbx_cleanup_after_zip --keep-build "$REPO_DIR"`), while STILL immediately deleting all no-longer-needed artifacts (unused/detached git worktrees + `git worktree prune`, `build/cov`, `build/cargo/doc`, `*.profraw`, temporary scratch dirs).
       - **Safety-Net Allowlist-Guarded `ENOSPC` & PID-Exhaustion Janitor (`gemini_backend.py watch`):** As a backstop if any worker (whether `DONE_RESUME`/`DONE_WAIT` or `LIVE` stuck `>= 2m`) matches `DISK_FULL_RE` (`No space left on device`, `ENOSPC`, `free inodes`, `48 KiB`, `free up disk space`, `system storage details`) **OR** `PID_EXHAUST_RE` (`Errno 11`, `Resource temporarily unavailable`, `process limit`, `pids.max`, `PID exhaustion`, `fork: retry`), `watch` automatically dispatches **ONE** janitor per account (with a 10-minute cooldown, holding sibling resumes for 120s instead of stampeding them) carrying the account's **complete multi-project live `convId` allowlist** (`load_sessions_raw()`, protecting `zed`, `pnp`, and any other project's active sessions), terminating stray/orphan background `cargo`/`rustc`/`rust-lld`/`zedc`/`sleep`/`tail` processes in dead `c_*` directories (never PID 1 or the shell daemon), persisting `/working_dir/.mbx/live_allowlist.txt`, purging ONLY orphaned `c_<deadConvId>` directories, legacy `.zed_shared_target*`, redundant `.crate` archives, and stale doc/cov/incremental trees, tightening `mbx gc` (`1.5GiB` max / `8GiB` min free), and launching `/working_dir/.mbx/bin/vm-disk-watchdog.sh`.
   - **Shared-VM Container PID Limit (`[Errno 11] Resource temporarily unavailable`):**
     - All sessions on one account also share ONE container `pids.max` ceiling. Spawning many concurrent `cargo`/`rustc`/`mbx` processes, background polling loops, or leaving orphaned child processes behind from cancelled/retired workers exhausts `pids.max`, breaking `/execute_bash` across every worker on that account (`[Errno 11] Resource temporarily unavailable`).
     - **MANDATORY Worker Cleanup Whenever Resources Are No Longer Needed (STRICT RULE):**
       1. **After every completed job:** Immediately delete all builds (`build/`, `target/`, `build/cov`, `build/cargo/doc`, `*.profraw`), remove & prune all git worktrees (`git worktree remove --force <wt> && git worktree prune`), delete `/tmp/*` scratch files, and kill any background pollers/helpers you spawned (keeping ONLY `/working_dir/.mbx` if using Rust, and keeping the checkout ONLY when explicitly marked reusable `--keep-build`).
       2. **BEFORE releasing, cancelling, or retiring ANY worker whose builds/worktrees/temp files are no longer needed:** NEVER just delete the conversation via `release` and leave its `/working_dir/c_<convId>` directory, build trees, git worktrees, temp files, or stray child processes abandoned on the shared container! Send a cleanup prompt FIRST (or run an allowlist-guarded account janitor) to kill any stray background processes owned by that task and `rm -rf --one-file-system --preserve-root=all` its obsolete builds/worktrees/temp files/checkout, and ONLY THEN call `release`!
       3. **Offload Heavy Non-PMU Compute to Colab `--high-mem` Whenever Local Load Is Elevated:** Run heavy non-PMU Rust builds, `clippy`, `doc`, `llvm-cov`, Lean 4 proofs, and full test/fuzzer batteries across the 8-account Colab `--high-mem` farm (`fleet_resources.py colab provision` + `colab exec`, which auto-reaps immediately on exit!) instead of saturating the local workstation; reserve local CPU for Core-0 Hardware-PMU scaling assertions (`ZED_BENCH_REQUIRE_PMU=1`) and lightweight coordination.
   - **Practical Concurrency Sweet Spot:**
     - **Hard cap:** `15` tracked/running slots per Ultra account (`--max-active-per-acct 15`).
     - **Workload mix per account:** Keep **`<= 8–10` heavy Rust-compiling workers** active simultaneously per account (up to **`12–15`** when mixed with lighter pure-Zed, Lean 4, C11, charting, or docs jobs) so RAM (`3.5 GiB` scheduler budget) and disk (`4 GiB` cache + `>= 4 GiB` free floor) stay completely OOM-free and `ENOSPC`-free.

    - **Multi-Project Shared-VM Safety (Multiple Projects on One Account VM):**
      - Use the project-agnostic [`agent-browser-dev/sandbox_mbx_env.sh`](agent-browser-dev/sandbox_mbx_env.sh) (with `MBX_PROJECT=<projName>`).
      - **ONE shared VM-wide `/working_dir/.mbx` root** across all projects on that account ensures: (a) a single machine-wide `mbx` scheduler bounds total RAM (`3.5 GiB`) and CPUs (`2`) across ALL concurrent projects simultaneously (preventing Project A + Project B from double-spending the 7.8 GiB RAM ceiling); (b) a single automatic GC (`4 GiB` max / `4 GiB` min free / `1m` interval) bounds combined disk use across all projects; (c) shared third-party crates (`serde`, `syn`, `clap`, `tokio`, `blake3`, ...) compile once per VM and hardlink across projects with zero action-key collisions.
      - **Strict per-project isolation:** `MBX_SHIMS_DIR=/working_dir/.mbx/shims/<projName>` (outside git trees), `MBX_TARGET_VIEWS=true` + `MBX_TARGET_LANES=true` (isolated per-checkout managed target views), per-project fallback `CARGO_TARGET_DIR=/working_dir/.shared_target_<projName>` (serialized by ONE machine-wide `flock /working_dir/.mbx/build.lock`), conditional `lld` flags (only appended if `lld` is installed), and per-project checkout dirs `/working_dir/work_<projName>_<taskSlug>`. Never delete `/working_dir/.mbx` or another project's `/working_dir/work_<otherProj>_*` directory!

### Multi-`agy`-Instance Project Ownership & Worker Lifecycle (MANDATORY)

Multiple independent `agy` sessions can share the same Chrome `gemini-pool` browser session and worker pool concurrently without ever stealing or interfering with each other's workers:

1. **Mandatory First Line (`# Project: <projName>`):**
   - Every worker launched from an `agy` session MUST have `# Project: <projName>` as the **very first line of its first prompt**, using one consistent short project name derived from that `agy` session's task (e.g., `# Project: zed`, `# Project: frobenius`, `# Project: physics`).
   - `gemini_backend.py` enforces this automatically via `--project <projName>` (`ensure_project_header`) and also parses `# Project: <projName>` from `hNvQHb` (`t[2][0][0]`).
2. **Exclusive Ownership & Claiming ONLY Unnamed Workers:**
   - Always pass `--project <projName>` to `watch`, `claim`, `prompt`, `prompt-batch`, `new-worker`, `release`, `scan`, and `audit-effort`.
   - A watcher launched with `--project <projName>` ONLY monitors, approves, resumes, aborts, downloads, and dispatches workers owned by `<projName>`, defaulting to isolated per-project queues/dirs (`~/.cache/gemini-web-fleet/dispatch_<projName>`, `/tmp/fleet_dl_<projName>`, `/tmp/fleet_dl_<projName>/events.jsonl`).
   - All shared state writes (`gemini_backend_sessions.json`, `gemini_backend_state.json`) are serialized via `gemini_fleet_state.lock`, and all Chrome RPCs via `gemini_pool.lock`.
   - An `agy` instance can **ONLY grab/claim unnamed (`FREE`) workers** (`project: null`). Targeting any worker owned by a different project fails closed with `PROJECT_OWNERSHIP_CONFLICT`.
3. **Release Finished Workers Immediately Unless Reusing Context/Build Tree:**
   - Once a worker reaches `DONE+DL` and its artifact is downloaded:
     - **If you are NOT immediately assigning a follow-up task** that benefits from the conversation's full context or warm build tree: immediately call `gemini_backend.py --project <projName> release <worker...>` (or queue `{"project": "<projName>", "release": [...]}`). This deletes the Gemini conversation via `useDeleteConversationMutation`, clears `(convId, project)` to `(null, null)`, **removes the project badge from the worker's summary box**, and returns the slot to the unnamed `FREE` pool so this or another `agy` instance can immediately claim it with a fresh `# Project:` session.
     - **If you intend to keep using the worker** (reusing its context or warm build tree): you may hold onto it, **but you MUST immediately assign its next work unit** — never leave named/owned workers parked idle!

### Authoritative Worker State Classification

| State | Authoritative Backend Condition (`hNvQHb`) | Automated Controller Action |
| :--- | :--- | :--- |
| **`WORKING`** | `candState == [1]` and `(respId, stepCount, lastStep)` changed within `< 15m` (`< 8m` if `stepCount == 0`) | Keep waiting — ignore any false UI error overlay. |
| **`ZOMBIE`** | `candState == [1]` and `(respId, stepCount, lastStep)` unchanged for `>= 15m` (`>= 8m` at `0` steps) | Send `NkpXw` abort (`[1] -> [2]`) then immediately submit `Continue` prompt (capped at 2 auto-restarts per conv). |
| **`DONE+DL`** | `candState == [2]`, `dlUrls.length > 0`, and `respId != ackedRespId` | Download `.zip` directly via `&authuser=<K>` into `/tmp/harvest_<name>/`, audit & merge, call `mark_acked(...)` → broadcasts `ACK` to flip panel card to **`IDLE`**. |
| **`APPROVAL`** | `candState == [2]`, `0` download URLs, `hasApprovalCard` in `rawTurn` (`remyConfirmationCard`, `action_card_content`, `"Hand off tasks to Gemini"`, `"Are you sure you want to proceed"`) | **Instant non-LLM programmatic approval (`watch` defaults ON):** Auto-approves genuine Computer Use `Confirm`/`Allow`/`Proceed`/`Run` cards via direct GraphQL `executeSubscription` (zero tabs, zero popups, zero LLM intervention!), **strictly declining** Google Apps/Drive connectors and automatically sending **"No thank you"** on **"Hand off tasks to Gemini"** dialogs, then verifies `candState == [1]`. |
| **`RESUME`** | `candState == [2]`, `0` download URLs, `isFailedTurn` / empty mid-run stop / `respTail` or `lastStep` matches sandbox stop, `"Resume"`, `"Continue"`, `"Try again"`, `"Something went wrong"`, `"Gemini can't respond right now"`, or `DONE_WAIT` with 0 zips | **Instant non-LLM programmatic injection (`watch` defaults ON):** Immediately injects `"Resume / Try again — ..."` (or `"Resume — ..."`) + workspace continuation prompt at `4 Neon High` (`THINKING_LEVEL_EXTENDED`) via direct GraphQL API (up to 5/acct/cycle, `4s` fast-retry interval whenever any pending resume/approval remains) without resetting workspace or waiting for LLM intervention. |
| **`IDLE`** | `candState == [2]` and `respId == ackedRespId` (or clean finished state) | Ready for next task assignment (displays `"Done + output downloaded; idle"` in Fleet Panel). |

### 100% Zero-Tab Direct GraphQL Writes (Prompts, Resumes, New Workers & Safe Approvals)

**Do NOT navigate tabs, open `window.open('zed_fleet_runner')` popups, or simulate clicks on composer/Allow buttons.** Gemini Web's official same-origin HTTP subscription endpoint (`POST /u/<K>/_/BardChatUi/graphql/schemas/GEMINI_WEB_GRAPHQL/executeSubscription`) handles **every** write natively using genuine logged-in browser cookies + `/xsrfToken` + the wire-format Protobuf `x-goog-ext-525001261-bin` routing header (with zero BotGuard spoofing and zero minified JS symbols):

1. **Zero Minified Symbols & Self-Healing Query Signatures:**
   - Server-side Wiz RPC IDs (`hNvQHb`, `MaZiqc`, `NkpXw`) and GraphQL operation names (`graphqlSubscriptionChatTransportSubscription`, `SavedConversationPageQuery`, `useModelPreferenceMutationMutation`, `ChatLayoutSurfaceBootstrapQuery`, `getUsageInfo`) are stable backend protocol contracts.
   - Wiz bootstrap keys (`SNlM0e`, `cfb2h`, `FdrFJe`, `oPEP7c`, `W3Yyqf`) have value-shape regex fallbacks, and persisted GraphQL `querySignature` hashes (`2/...`) are automatically re-discovered from live `gstatic.com` chunks by stable operation name whenever Google deploys a new frontend build.
2. **True `4 Neon High` Effort Enforcement (Never Low):**
   - Gemini's Web UI hides the Thinking-level menu in `Task` (`FEATURE_MODE_REMY`) mode, silently submitting every Web UI Task turn at `THINKING_LEVEL_STANDARD` (Low).
   - Sending `x-goog-ext-525001261-bin` (field `15=3` `MODE_CATEGORY_PRO`, field `16=2` `THINKING_LEVEL_EXTENDED`) alongside `clientCapabilities: ["AST", "SIMPLIFIED_CONVERSATION_TURN_CONTRACT", "MULTI_MODE_PICKER", ...]` runs Tasks on server-verified **`"4 Neon High"` (`THINKING_LEVEL_EXTENDED`)**.
   - **Never** send `THINKING_LEVEL_DEEP_THINK` (`3`) for `4 Neon` (`MODE_CATEGORY_PRO`): Google's server silently clamps it down to `THINKING_LEVEL_STANDARD` (Low). Always verify `SavedConversationPageQuery` returns `thinkingLevel === "THINKING_LEVEL_EXTENDED"` and `modelAttributionName === "4 Neon High"` (`effortVerified: true`).
   - Run `python3 agent-browser-dev/gemini_backend.py audit-effort` anytime to verify zero active tasks are running at Low effort.
3. **Programmatic Zero-Tab Computer Use Approvals (With Strict Drive/Workspace & Personal-Assistant Guard):**
   - Before approving any `DONE_APPROVAL` turn, fetch `SavedConversationPageQuery` and inspect `remyConfirmationCard` (`headerText`, `bodyText`, `groupedPrimaryActions`, `groupedSecondaryActions`).
   - **"Hand off tasks to Gemini" dialog (personal-assistant promo):** Sometimes a **"Hand off tasks to Gemini"** dialog pops up on worker sessions (either as a DOM modal/dialog or confirmation card). We do NOT need it — it is a personal-assistant feature. **Always click `"No thank you"`** (handled automatically by `dismissBenignDialogsIn` in `gemini_fleet_panel.js` and declined/refused in `gemini_backend.py` — NEVER enable or accept it!).
   - If `headerText`/`bodyText` mentions Google Drive / Workspace / Gmail / Calendar / Keep / Tasks / YouTube connectors (`DENY_CTX_RE`) → **REFUSE immediately** (never approve!).
   - Otherwise extract `action.userQuery` (normally `"Allow"`) and submit it directly via `executeSubscription` (`isConfirmationResponse: true`) at **`4 Neon High`**.
4. **Zero-Tab Provisioning (`new-worker` / `+ worker`):**
   - Submit the initial readiness/task prompt via `executeSubscription` without `conversationContinuationIdentifiers`; harvest the newly assigned `convId` straight from the `ROUTED` stream frame (~2s) with zero popups or tabs.
5. **Single Permanent Visualizer Tab:**
   - Because `gemini_backend.py` never navigates the attached tab away from `/u/0/app`, mount the **Gemini Fleet Control Panel** directly on the attached `gemini-pool` tab via `python3 agent-browser-dev/gemini_panel.py --session gemini-pool inject --seed --wait-secs 3` so the visualizer stays live and visible permanently!

---

## 3. Single-Tab Gemini Fleet Control Panel (Full UI Replacement)

Instead of keeping 40 broken Gemini tabs open, the user opens **one single tab** on `https://gemini.google.com/u/0/app`, and we unwire and replace its entire Angular UI with our clean, zero-lag, dark telemetry dashboard ([`agent-browser-dev/gemini_fleet_panel.js`](agent-browser-dev/gemini_fleet_panel.js), injected via [`agent-browser-dev/gemini_panel.py`](agent-browser-dev/gemini_panel.py)).

### Strict Browser Security & Lifecycle Design

1. **CSP Trusted-Types Compliance (`Content-Security-Policy: require-trusted-types-for 'script'`):**
   - **ZERO** `.innerHTML`, `.outerHTML`, `insertAdjacentHTML`, `document.write`, or `eval()` anywhere in the panel. Build 100% of DOM nodes via a pure `el(tag, props, ...children)` helper (`document.createElement`, `textContent`, `styleEl.textContent`).
2. **Clean Unwiring of Broken Angular:**
   - Snapshot `window.WIZ_global_data` (`SNlM0e`, `cfb2h`, `FdrFJe`, `oPEP7c`, `W3Yyqf`) into `sessionStorage` BEFORE touching the DOM.
   - Clear all existing Angular/WebChannel `setTimeout`/`setInterval` IDs, remove `<chat-app-orchestrator>`, `<chat-app>`, and `.cdk-overlay-container`, hide stray body elements, and mount `#zed-fleet-root` over the full viewport (with a 1-click **Restore Gemini UI** button calling `location.reload()`).
3. **Zero-Focus Injection Into Existing Approved Session:**
   - Use `python3 agent-browser-dev/gemini_panel.py --session gemini-pool inject --seed --wait-secs 3` (or add `--target-url exact:https://gemini.google.com/u/0/app --restore-tab` if targeting another tab inside the already-approved `gemini-pool` session — **zero `"Allow remote debugging?"` dialog!**) to pre-seed active sessions & acked `respId`s and mount `agent-browser-dev/gemini_fleet_panel.js` permanently on the single attached tab.

### Panel UX Layout & Real-Time Sync

- **Top Account Strip (Lane A — Gemini Web UI Compact Quota & Pool Cards):**
  - Auto-discovers all logged-in `/u/0/`..`/u/K/` accounts via `UsagePageRefetchQuery` (stopping automatically when `/u/K/` aliases `/u/0/`).
  - Each compact card shows: `u/<i>`, plan badge (`AI Ultra` vs `Workspace`), slim **5h** and **Wk** quota percentage bars (**reset countdowns shown ONLY when `> 90%`**; hover tooltip always shows exact reset time), `working · tracked` counts, and **`- worker` / `+ worker`** buttons.
  - **Graceful Worker Pool Sizing (`+ worker` / `- worker`):**
    - `- worker` decrements the account's `targetWorkers`. Finished (`IDLE` / `DONE+DL`) workers retire immediately; if tracked drops below active working workers, excess working slots get an amber **`Draining`** badge and stay live until they reach `DONE+DL` (or downloaded `IDLE`), at which point they retire automatically.
    - `+ worker` un-drains a draining worker first, restores a retired slot if present, or provisions a fresh Gemini session and harvests its new `convId`, capped at **`15` workers per account** (Google's hard concurrent-task limit).
    - Exposes `window.__ZED_FLEET_PANEL__.getProvisionedTargets()` for local tooling.
- **Multi-Resource Strip (Parallel LLM Lanes B1/B2 & Colab Compute Offload):**
  - Renders 4 compact cards directly below Lane A: **`pi · Gemini API Keys`** (`~/.env` packed `api0..api<n-1>`, Lane B1), **`pi · 3P Ultra OAuth`** (`g0..g<n-1>`, Lane B1), **`agy CLI · Multi-Account`** (`g0..g<n-1>` Gemini weekly % remaining + `HELD`/`ACTIVE` Lane B2 badge), and **`Colab · High-Mem Compute`** (`g0..g<n-1>` CU balances + active/max `hm` VMs, Non-PMU).
  - Displays a clickable **`⚠ N Setup Gap(s)`** modal with 1-click Copy buttons for every missing/expired account's exact login command.
  - Seeded automatically on `gemini_panel.py inject --seed` and live-updated without focus steal via `gemini_panel.py sync-resources` / `fleet_resources.py survey --push-panel` (`BroadcastChannel` `RESOURCES_UPDATE`).
- **Bottom Worker Views — `LLM workers` + Divider + `Computational workers` (Listed Last):**
  - **`LLM workers`:** Displays worker boxes for **all LLM resources** — Gemini Web UI sessions (`u/0..u/8`), `pi` Gemini API Keys (`pi·API` `api0..api<n-1>`), `pi` 3P Ultra OAuth (`pi·OAuth` `g0..g<n-1>`), and commandline `agy` CLI accounts (`agy·CLI` `g0..g<n-1>`), with active `WORKING` CLI/API workers surfaced alongside active Web UI slots and full live metadata inside **`Inspect`**.
  - **Visual Divider + `Computational workers` (listed last):** Separated cleanly below `LLM workers`, rendering one worker box for every active Google Colab `--high-mem` VM (`Colab · g<i>` + session name, live offloaded job line, `8-core · 50 GB` / GPU shape, CU balance & burn rate, plus standby boxes for accounts with `0` active VMs).
  - Filter pills (`All`, `Working`, `Done+DL`, `Approval`, `Resume`, `Zombie`, `Idle`, **`Free`**), Account dropdown, **Project dropdown** (`All Projects`, `Unnamed / Free`, per-project), Search input (matches worker, project, status), and Auto-Approve toggle.
  - **Per-worker Project Badge:** Each active worker's summary box displays a color-coded `<projName>` badge beside its name; when a worker is released/closed (`FREE`, no active session), **the project badge is immediately removed** and the card shows `"No active session — available to claim"`.
  - **Zero `WORKING -> UNKNOWN` Status Loss:** `push_state_to_panel` always hydrates missing fields from disk state, `seedSessions` never lets `UNKNOWN` overwrite known worker states, `updateSessionFromTurn` tolerates single transient glitches, and `pollAllSessions` skips `FREE` slots and sessions freshly pushed (`< 35s`) by backend watchers.
  - **Inspect-only cards (zero manual action clutter):** No `Download .zip`, `Abort`, `Prompt`, `Poll`, `Open UI`, or `Hide` buttons — only **`Inspect`** on active sessions.
  - Displays **only the single latest status update line** (`Step N · <lastStep>`), **`"Done + output downloaded; idle"`** for finished/downloaded sessions, or **`"No active session — available to claim"`** for released unnamed slots. Full thinking-step history and final output text live exclusively inside the **`Inspect`** modal.
- **Real-Time Zero-Focus `BroadcastChannel('zed_fleet_sync_v1')` Sync:**
  - Whenever `gemini_backend.py` downloads a `.zip` or calls `mark_acked(...)`, it broadcasts `{ type: 'ACK', acct, convId, respId, name }` over `BroadcastChannel('zed_fleet_sync_v1')` (zero tab switch, zero focus steal) — **instantly flipping that worker to `IDLE` (`"Done + output downloaded; idle"`)** in the live panel and triggering graceful drain retirement if queued.
  - Prompt submissions similarly broadcast `PROMPT_STARTED` to immediately flip the card to `WORKING`.
- **Fail-Closed Human-in-the-Loop CAPTCHA Modal:**
  - Any `opaqueredirect` / HTTP `429` / `/sorry` redirect halts all polling timers immediately, shows a high-contrast CAPTCHA modal with **"Open CAPTCHA Challenge"** and **"CAPTCHA Cleared — Resume"**, passively monitors `popup.location.pathname` (never interacting with CAPTCHA DOM), closes the challenge window as soon as the human clears it, caches the fresh `SNlM0e` token, and resumes cleanly.

### Standard CLI Commands

Set `FLEET_DIR` to the `agent-browser-dev/` directory next to this skill file (e.g., `FLEET_DIR=/path/to/skills/agent-browser-dev`):

```bash
# 1. Inject / hot-swap the Single-Tab Fleet Control Panel onto the attached gemini-pool tab
python3 "$FLEET_DIR/gemini_panel.py" --session gemini-pool inject --seed --wait-secs 3

# 2. Check live plan tiers, 5h/weekly/daily quotas, and exact reset times across accounts
python3 "$FLEET_DIR/gemini_backend.py" quota 0 1 2 3 4 5 6 7 8

# 3. Scan all tracked workers gently round-robin in <=6-item chunks (zero tab switch!)
python3 "$FLEET_DIR/gemini_backend.py" scan

# 4. Audit server-recorded model & thinkingLevel across all tracked workers (confirm 0 Low-effort turns)
python3 "$FLEET_DIR/gemini_backend.py" audit-effort

# 5. Provision a brand-new 4 Neon High Task worker via direct GraphQL API (zero tabs/popups!)
python3 "$FLEET_DIR/gemini_backend.py" new-worker 0 --file /tmp/task_prompt.txt --model "4 Neon" --effort high

# 6. Dispatch a prompt, resume, or round-robin multi-account batch at 4 Neon High (zero tabs!)
python3 "$FLEET_DIR/gemini_backend.py" prompt u1_5 --continue --model "4 Neon" --effort high
python3 "$FLEET_DIR/gemini_backend.py" prompt-batch /tmp/jobs.json --stagger-s 1.5 --model "4 Neon" --effort high

# 7. Programmatically approve safe Computer Use confirmation cards at 4 Neon High (refuses Drive connect!)
python3 "$FLEET_DIR/gemini_backend.py" approve u2_7 u3_10 --model "4 Neon" --effort high

# 8. Direct-download a completed .zip across any account (auto-broadcasts ACK -> IDLE)
python3 "$FLEET_DIR/gemini_backend.py" download u3_4 /tmp/harvest_u3_4 --ack

# 9. Abort a confirmed zombie directly on the backend (NkpXw: [1] -> [2])
python3 "$FLEET_DIR/gemini_backend.py" abort u0_3

# 10. List unnamed FREE worker slots available to claim by any agy instance
python3 "$FLEET_DIR/gemini_backend.py" list-free

# 11. Claim unnamed FREE slots for a project (auto-prepends `# Project: <projName>` on line 1!)
python3 "$FLEET_DIR/gemini_backend.py" --project myproj claim /tmp/claim_jobs.json --stagger-s 1.5 --model "4 Neon" --effort xhigh

# 12. Close/delete finished Gemini session(s) and release slot(s) back to unnamed FREE pool
python3 "$FLEET_DIR/gemini_backend.py" --project myproj release u0_5 u2_8

# 13. Run a project-scoped cooperative background watcher (multiple agy instances can run concurrently!)
python3 "$FLEET_DIR/gemini_backend.py" watch \
  --project myproj --daemon --interval 25 --spacing-ms 750 \
  --zombie-mins 14 --zero-step-zombie-mins 5 \
  --auto-abort-zombies --auto-approve --auto-resume --auto-resume-wait \
  --model "4 Neon" --effort xhigh
```

---

## 4. Authoring High-Quality Autonomous Worker Prompts

Always generate prompt files via **Python raw strings (`r"""..."""`)** or **single-quoted `<<'EOF'` heredocs** — NEVER unquoted `<<EOF` (bash executes backtick-quoted commands/filenames inside unquoted heredocs and blanks them out). Never pass a local file path as positional prompt text (`--file <path>` or `@<path>` only).

Every worker prompt MUST include:

0. **Mandatory Line 1 (`# Project: <projName>`):** The very first line of the first prompt on any newly started/claimed session MUST be `# Project: <projName>` using one consistent short project name for all workers launched by that `agy` session (auto-enforced by `gemini_backend.py --project <projName>`).
1. **Mandatory Step 0 (Non-Destructive Fresh Sync — Never Work on a Stale Tree):**
   ```text
   git fetch origin && git checkout -B <task-branch> origin/main
   ```
   (Verify `HEAD` includes latest `origin/main` before reading or editing any file. Avoid `git reset --hard && git clean -fd` on step 1 to avoid triggering unnecessary safety confirmation cards.)
2. **Strict Disjoint File Ownership:** Name exact in-scope files/directories AND explicitly list excluded sibling directories so parallel workers never collide.
3. **Canonical Auto-Formatting Rule (Never Hand-Wrap `.zed` Files):**
   Always instruct workers to format modified `.zed` files via `zedc fmt <file.zed>` (1 file/call) and verify with `zedc fmt --check <file.zed>` + `zedc check --deny-warnings --dot-assign <file.zed>`.
4. **Full Verification, Coverage, Parity & Hardware-PMU Gates:**
   - Static/build gates (`cargo fmt --all -- --check`, `xtask check-dag`, `xtask check-lean-gate`, `clippy --all-targets --all-features -D warnings`, `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --all-features`).
   - Hygiene: `OVER_500 = 0`, `OVER_110 = 0`, `<= 80` LOC/prod fn, `#![forbid(unsafe_code)]`, zero `/home/` paths, zero AI vendor names, zero `Co-Authored-By:`, zero `.py` files in repo.
   - Consolidated `--all-features` `cargo llvm-cov`: **strictly `>= 95.00%` unrounded** across Regions, Functions, and Lines (`FILES_BELOW_95_UNROUNDED = 0`).
   - 4-way differential parity (`--interp == --opt off == --opt release == stripped AOT ELF < 1 MB`, `0` compiler symbols, `live_objects() == 0`) under `ZED_RT_ASSERT_UNIQUE=1`.
   - Pinned Core-0 Hardware-PMU `1x -> 8x` scaling (`ZED_BENCH_REQUIRE_PMU=1 taskset -c 0 --profile bench-test -- --test-threads=1`, `<= 9.0x` preferred / `< 10.5x` hard cap / `<= 1.5x` `O(1)` `ExpectZero`) + fail-closed negative controls (`WorkLimitExceeded`, `UnexpectedAllocation`).
5. **Mandatory Autonomous-Completion Clause:** Explicitly instruct: *"Do NOT stop to ask for confirmation about whether to continue at any step; complete all edits, verification gates, post-test rebase, and `.zip` packaging autonomously."*
6. **Mandatory Post-Test Rebase-Until-Clean Loop & `.zip` Provenance:**
   - **AFTER** all tests, coverage, parity, and PMU benchmarks pass:
     ```bash
     while true; do
       git fetch origin
       CUR_BASE="$(git merge-base HEAD origin/main)"
       HEAD_MAIN="$(git rev-parse origin/main)"
       [ "$CUR_BASE" = "$HEAD_MAIN" ] && break
       git rebase origin/main
       # If any conflict OR potentially-colliding upstream edits occurred,
       # resolve cleanly and RE-RUN all tests, coverage, and PMU benchmarks before looping again!
     done
     BASE_COMMIT="$(git rev-parse origin/main)"
     ```
   - Verify forward AND reverse `git apply --check changes.patch` on a clean detached worktree at `BASE_COMMIT`, then **immediately remove that detached worktree and run `git worktree prune`** so zero unused worktrees remain.
   - Package and verify one downloadable `.zip` **outside** the checkout directory containing: `BASE_COMMIT.txt` (40-char SHA), `changes.patch`, `cov_summary.txt` (if Rust touched), `REPORT.md`, and verbatim `verification_logs.txt`.
7. **Mandatory Proactive Post-Deliverable Cleanup Clause (Every Prompt MUST Specify One-Off vs Keep-Build):**
   - Never wait for `ENOSPC` — instruct the worker explicitly to delete every resource it no longer needs **immediately after writing & verifying the downloadable `.zip`** (keeping ONLY the shared Mr. Boxington cache `/working_dir/.mbx` if Rust is used, and always pruning unused git worktrees):
     - **One-off session (default):** *"This is a one-off session. Immediately after verifying the downloadable `.zip` outside the repo directory, remove and prune all git worktrees (`git worktree prune`), delete all build trees (`build/`, `target/`, `build/cov`, `build/cargo/doc`, `*.profraw`), temp/scratch files, and the repo checkout itself (`mbx_cleanup_after_zip "$REPO_DIR"` / `zed_cleanup_repo_after_zip "$REPO_DIR"`). Keep ONLY the shared Mr. Boxington cache (`/working_dir/.mbx`) if using Rust."*
     - **Reusable session (ONLY when you plan to assign another task in this same session):** *"Keep the repo checkout and warm `mbx`-backed build tree in place for a follow-up task (`mbx_cleanup_after_zip --keep-build "$REPO_DIR"`), but immediately after verifying the `.zip`, remove and prune all unused git worktrees (`git worktree prune`) and delete `build/cov`, `build/cargo/doc`, `*.profraw`, and temporary verification scratch."*

---

## 5. Fast Conflict-Free Local Integration & Parallel Web Verifiers (`refs/verify/*`)

1. **Audit every delivered `.zip` independently before applying:** Inspect `BASE_COMMIT.txt`, `REPORT.md`, `cov_summary.txt`, `verification_logs.txt`, and scan added lines in `changes.patch` for banned strings (`/home/`, `Co-Authored-By:`, AI vendor names, `sorry`/`admit`/`axiom` in Lean, `.py` files).
2. **Fast-path merge when conflict-free:** Apply `changes.patch` cleanly (`git apply --check && git apply`), commit with an explicit file list (never `git add .`), push `origin main`, delete `/tmp/harvest_*` immediately via literal-path `rm -rf --one-file-system --preserve-root=all`, and call `mark_acked(...)` (which immediately broadcasts `ACK` to flip the Fleet Panel card to `IDLE`). Do **not** redundantly re-run full suites locally when verbatim worker logs already prove all gates passed cleanly on a conflict-free recent `BASE_COMMIT`.
3. **Parallel Web Verifier Pool (`refs/verify/<name>`):** Whenever a locally authored or conflict-resolved branch needs full remote test + `llvm-cov` + Core-0 PMU verification without saturating local CPU, push to `refs/verify/<name>` (triggers zero GitHub Actions CI runs), dispatch an idle Ultra worker to checkout `FETCH_HEAD` and return `verify-<name>-verdict.zip`, then delete `:refs/verify/<name>` after merging.

---

## 6. Clean Detach & Troubleshooting

### Clean Detach (Leaves Chrome & Open Tabs Running)

```bash
agent-browser --session gemini-pool close 2>/dev/null || true
```

Then uncheck remote debugging at `chrome://inspect/#remote-debugging` when finished.

### Failures Met in Practice & Fixes

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| Unsolicited `"Allow remote debugging?"` dialog in an unrelated browser window | Ran `agent-browser --auto-connect`, bare `agent-browser`, or opened a second raw CDP WebSocket | Always reuse the single approved `--session gemini-pool` session exclusively; select tabs via `tab <tabId>` within that session only. |
| `SORRY_REDIRECT` (`opaqueredirect`) or HTTP `429` | Polling burst, repeated HTML `/u/<K>/app` fetches, or back-to-back per-account navigations | Fail-closed immediately; pause all polling; let human clear the `/sorry` popup; ensure 4h `sessionStorage` XSRF cache, `>= 1600–1800ms` round-robin spacing, and `>= 60s` per-account action cooldown. |
| `Content-Security-Policy` Trusted Types error when injecting panel | Used `.innerHTML` / `.outerHTML` / `eval()` on `gemini.google.com` | Use 100% pure DOM APIs (`document.createElement`, `textContent`, `styleEl.textContent`). |
| `u/9` (or higher `/u/K/`) duplicates `u/0` quotas | Google multi-login aliases out-of-range `/u/K/` indices back to `/u/0/` | Fingerprint `u/0`'s quota pool timestamps + remaining credits and stop account discovery on the first exact match. |
| `ask_question` card fails with `no_editor` or `send_btn_missing_or_disabled` | Freeform `"Add something else"` `<textarea>` lives inside Shadow DOM and requires React's native value setter; stray sidebar `<input type="text">` can appear later in DOM order | Use deep Shadow-DOM `queryAllDeep`: prefer `placeholder ~= /add something else/i` via `HTMLTextAreaElement.prototype.value` setter + `input`/`change` + `Submit`, then `div[contenteditable="true"]` chat composer, then fallback `textarea`. |
| Worker stuck at `candState == [1]` for `>= 15m` (`ZOMBIE`) | Cloud sandbox OOM/timeout stranded turn in `[1]` without Stop button | Call `NkpXw` (`AbortGeneration`) to flip `[1] -> [2]` in 1 POST, then send `Continue` prompt. |
| Worker paused with `"Gemini can't respond right now"`, `"Try again later."`, `"Restarting your session to resume"`, or stopped sandbox VM | Transient server hiccup or VM turn/timeout cap (`candState == [2]`, `0` zips) | Match in `RESUME_TAIL_RE` (on both `respTail` and `lastStep`) and auto-submit standard `Continue` prompt without resetting workspace. |
| Panel card stays `DONE+DL` after local harvest | Local `gemini_backend.py` acked on disk without notifying panel tab | `mark_acked()` and `backend_download()` automatically post `{ type: 'ACK', acct, convId, respId, name }` on `BroadcastChannel('zed_fleet_sync_v1')`, flipping the card straight to **`IDLE`** with zero focus steal. |
| `"You have too many tasks running (limit: 15)"` on `new-worker`, `prompt`, or `approve` | Hit Google's hard per-account ceiling of **15 concurrent running Tasks** (including un-aborted `ZOMBIE` turns in `candState == [1]`) | Keep `<= 15` tracked workers per account (`--max-active-per-acct 15`), abort any `ZOMBIE` turns via `NkpXw` first, and wait for a running task to finish before starting another. |
| Sandbox OOM (`SIGKILL` / exit 137), `ENOSPC` / `lld SIGBUS` on `/working_dir`, or `"Blocking waiting for file lock on package cache"` | All sessions on one Gemini account (`u/i`) share **ONE `~7.8 GiB` RAM / `0 B` swap / `~15–20 GiB` `/working_dir` microVM**; running 15 uncoordinated `cargo` builds spawns 40–79 concurrent `rustc`s (`~1.0–1.5 GiB` + `2–4 GiB` disk each), and a naive shared `CARGO_TARGET_DIR` thrashes fingerprints across overlapping edits | (1) Source `scripts/sandbox_mbx_env.sh` from `ZedPL/zedc` (with `.mbx.toml` setting `share_workspace_root = true`, `share_out_dir = true`, `build_script_execution = true`): atomically installs static-musl **Mr. Boxington (`mbx` v2.2.0)** once per account VM under `/working_dir/.mbx/` (`SHA256`-verified), enables a shared content-addressed hardlink cache (`MBX_CACHE_DIR=/working_dir/.mbx/cache`, `MBX_SHARE_WORKSPACE_ROOT=true`, `MBX_RESTORE_HARDLINK=true`, `MBX_STORE_HARDLINK=true`, `MBX_CACHE_LINKS=true`, `MBX_CC=true`) so all 15 sibling checkouts keep isolated `build/cargo` dirs (zero fingerprint thrashing on overlapping edits!) while restoring all unchanged external + workspace crates via 0-byte hard links; (2) Let `mbx`'s Unix-socket machine-wide scheduler (`MBX_SCHEDULER=true`, `MBX_SCHEDULER_CPUS=2`, `MBX_SCHEDULER_MEMORY=3.5GiB`, `MBX_SCHEDULER_PRESSURE=true`, `MBX_SCHEDULER_TESTS=true`) admit cache hits immediately with zero lock wait while bounding real `rustc` misses + tests to `<= 3.5 GiB`, and run heavy `zedc check` calls via `zed_reserve_run 2GiB ...`; (3) Enforce tight automatic disk GC (`MBX_GC_MAX_TOTAL_SIZE=4GiB`, `MBX_GC_MIN_FREE_SIZE=4GiB`, `MBX_GC_INTERVAL=1m`, `MBX_INCREMENTAL=false`, `MBX_LEARNED_INCREMENTAL=false`), clean each checkout's own `build/`/`target/`/`*.profraw` before packaging `.zip`, and use canonical uniform low-RAM flags (`CARGO_INCREMENTAL=0`, `DEBUG=0`, `CGU=64/16`, `ZED_AOT_RT_LOW_MEM=1`, `ZED_AOT_RT_CACHE_DIR=/working_dir/.mbx/zed-aot-rt`, `-fuse-ld=lld -Wl,--threads=1`; NEVER `-C codegen-units=1` on dev/bench-test — increases peak LLVM RSS +28%), with automatic fallback to `flock /working_dir/.zed_cargo.lock` + shared `CARGO_TARGET_DIR` if `mbx` cannot be downloaded; (4) Keep `<= 8–10` heavy Rust-compiling workers active per account (mixing with lighter pure-Zed/C11/Lean/docs slots up to 15) and run daemon with `--zombie-mins 14 --zero-step-zombie-mins 5`. |
| Dashboard status blurbs omit `/`, `-`, `.` (e.g., `crateszedzirsrcfactsrs`) | Google's backend thinking-step summarizer itself strips path punctuation before emitting `cand[37][1][i][6]` (identical in `[0][0]`, `[4][0][0][1][2]`, and `[6]`) | Expected upstream server behavior — neither `gemini_fleet_panel.js` nor `gemini_backend.py` modifies step text. |
| All workers suddenly flash `WORKING -> UNKNOWN` and crawl back one-by-one | Dispatch-queue sync previously pushed bare `{acct, convId, name}` dicts (defaulting `kind` to `"UNKNOWN"`) with `liveUpdate: true`, which overwrote every card in `seedSessions` and forced a slow sequential poll | `push_state_to_panel` now always hydrates from `STATE_FILE["convs"]`, `seedSessions` refuses to overwrite known states with `UNKNOWN`, `updateSessionFromTurn` tolerates single transient glitches, and `pollAllSessions` skips recently pushed (`< 35s`) and `FREE` slots. |
| Skill-sync invariant | Controller/panel fixes drift out of docs | Always sync every controller/panel bugfix or architectural change into `agent-browser-dev/` + `agent-browser-dev.md` and commit + push the skills repo. |
