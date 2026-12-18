#!/usr/bin/env bash
# Multi-project shared-VM low-RAM build environment powered by Mr. Boxington (`mbx` v2.2.0).
#
# Source this script from ANY checkout of ANY project on a shared Linux microVM (e.g. a Gemini
# account VM where up to 15 workers across ONE OR MORE projects share ~7.8 GiB RAM, 0 B swap,
# and ~15-20 GiB disk under `/working_dir`):
#
#   export MBX_PROJECT="<projName>"   # optional; auto-derived from git root / dirname
#   source sandbox_mbx_env.sh
#
# Multi-project safety guarantees on the same physical machine / account VM:
#   1. ONE shared VM-wide `mbx` root (`/working_dir/.mbx`) & content-addressed cache
#      (`MBX_CACHE_DIR=/working_dir/.mbx/cache`):
#        - Action keys hash compiler + crate + flags + source, so distinct projects NEVER collide.
#        - Shared third-party crates (`serde`, `syn`, `clap`, `tokio`, `blake3`, ...) compile ONCE
#          per VM across ALL projects and restore via 0-byte hard links.
#        - Sibling checkouts of the SAME project share workspace crates via `MBX_SHARE_WORKSPACE_ROOT=true`
#          while `MBX_TARGET_VIEWS=true` + `MBX_TARGET_LANES=true` keep every checkout's managed
#          target isolated (zero fingerprint thrashing even on overlapping edits!).
#   2. ONE machine-wide CPU + memory + Linux PSI pressure scheduler (`MBX_SCHEDULER=true`,
#      `MBX_SCHEDULER_MEMORY=3.5GiB`, `MBX_SCHEDULER_CPUS=2`):
#        - Because all projects point at the SAME `MBX_CACHE_DIR`, they share ONE scheduler daemon
#          and NEVER double-spend the VM's ~7.8 GiB RAM ceiling across concurrent projects!
#        - Cache hits restore immediately without blocking; real `rustc` misses & tests wait cleanly.
#   3. ONE machine-wide automatic disk GC (`MBX_GC_MAX_TOTAL_SIZE=4GiB`, `MBX_GC_MIN_FREE_SIZE=4GiB`,
#      `MBX_GC_INTERVAL=1m`):
#        - Prevents combined builds from multiple projects from ever filling `/working_dir` (`ENOSPC`/`SIGBUS`).
#   4. Per-project isolated shims (`MBX_SHIMS_DIR=/working_dir/.mbx/shims/<proj>`) and per-project
#      fallback `CARGO_TARGET_DIR` (serialized by ONE machine-wide `flock /working_dir/.mbx/build.lock`)
#      so non-overlapping projects never dirty each other's git trees or corrupt target directories.

_mbx_shared_root="${MBX_SHARED_ROOT:-${ZED_SHARED_ROOT:-/working_dir}}"
_mbx_ver="v2.2.0"
case "$(uname -m)" in
  aarch64|arm64)
    _mbx_arc="mbx-aarch64-unknown-linux-musl.tar.gz"
    _mbx_sha256="e333266aef198510fd0547ad9237b6bd3895337c7d1208e0b5aa16817e057464"
    ;;
  *)
    _mbx_arc="mbx-x86_64-unknown-linux-musl.tar.gz"
    _mbx_sha256="da6408db1e6f546a7193efc2f9400912d801790c9e9a36ec269bdc39a053e1cc"
    ;;
esac

# Derive a clean per-project slug without mutating the git working tree.
_mbx_raw_proj="${MBX_PROJECT:-${PROJECT_NAME:-}}"
if [ -z "${_mbx_raw_proj}" ]; then
  _mbx_git_top="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
  _mbx_raw_proj="$(basename "${_mbx_git_top}")"
fi
_mbx_proj_slug="$(printf '%s' "${_mbx_raw_proj}" | tr -cs 'A-Za-z0-9._-' '_' | sed 's/^_//;s/_$//')"
[ -n "${_mbx_proj_slug}" ] || _mbx_proj_slug="default"

_mbx_root="${_mbx_shared_root}/.mbx"
_mbx_bin="${_mbx_root}/bin/mbx"
_mbx_shim_dir="${_mbx_root}/data/mbx/bin"

mkdir -p "${_mbx_root}/bin" "${_mbx_root}/cache" "${_mbx_root}/data" \
  "${_mbx_root}/cfg" "${_mbx_root}/shims/${_mbx_proj_slug}" 2>/dev/null || true

# Canonical low-RAM Cargo profile flags (uniform across checkouts so mbx cache keys match).
export CARGO_INCREMENTAL=0
export CARGO_PROFILE_DEV_DEBUG=0
export CARGO_PROFILE_TEST_DEBUG=0
export CARGO_PROFILE_BENCH_TEST_DEBUG=0
export CARGO_PROFILE_DEV_CODEGEN_UNITS=64
export CARGO_PROFILE_TEST_CODEGEN_UNITS=64
export CARGO_PROFILE_BENCH_TEST_CODEGEN_UNITS=16

# Append low-RAM lld flags only if lld is available and not already present in RUSTFLAGS.
if command -v ld.lld >/dev/null 2>&1 || command -v lld >/dev/null 2>&1; then
  case " ${RUSTFLAGS:-} " in
    *"-fuse-ld=lld"*) ;;
    *) export RUSTFLAGS="${RUSTFLAGS:+${RUSTFLAGS} }-C link-arg=-fuse-ld=lld -C link-arg=-Wl,--threads=1" ;;
  esac
fi

# Preserve Zed-specific AOT runtime cache knobs when building Zed (harmlessly omitted for other projects).
if [ "${_mbx_proj_slug}" = "zed" ] || [ -f "${PWD}/crates/zedc/Cargo.toml" ] || [ -n "${ZED_AOT_RT_LOW_MEM:-}" ]; then
  mkdir -p "${_mbx_root}/zed-aot-rt" "${_mbx_shared_root}/.zed_shared_bin" 2>/dev/null || true
  export ZED_AOT_RT_LOW_MEM=1
  export ZED_AOT_RT_CACHE_DIR="${_mbx_root}/zed-aot-rt"
fi

if [ ! -x "${_mbx_bin}" ] || [ ! -x "${_mbx_shim_dir}/cargo" ]; then
  if command -v flock >/dev/null 2>&1 && command -v curl >/dev/null 2>&1; then
    flock "${_mbx_root}/install.lock" bash -c '
      set -euo pipefail
      mbx_root="$1"; ver="$2"; arc="$3"; want_sha="$4"
      mbx_bin="${mbx_root}/bin/mbx"
      shim_cargo="${mbx_root}/data/mbx/bin/cargo"
      if [ ! -x "${mbx_bin}" ]; then
        tmp="$(mktemp -d "${mbx_root}/dl.XXXXXX")"
        trap "rm -rf -- \"${tmp}\"" EXIT
        url="https://github.com/jdx/mr-boxington/releases/download/${ver}/${arc}"
        curl -fsSL --connect-timeout 15 --max-time 90 "${url}" -o "${tmp}/${arc}"
        printf "%s  %s\n" "${want_sha}" "${tmp}/${arc}" | sha256sum --check --strict - >/dev/null
        tar -xzf "${tmp}/${arc}" -C "${tmp}"
        chmod +x "${tmp}/mbx"
        mv "${tmp}/mbx" "${mbx_bin}.tmp.$$"
        mv -f "${mbx_bin}.tmp.$$" "${mbx_bin}"
      fi
      if [ ! -x "${shim_cargo}" ]; then
        XDG_DATA_HOME="${mbx_root}/data" \
        XDG_CONFIG_HOME="${mbx_root}/cfg" \
        XDG_CACHE_HOME="${mbx_root}/cache" \
        "${mbx_bin}" setup --yes >/dev/null 2>&1 || true
      fi
    ' _ "${_mbx_root}" "${_mbx_ver}" "${_mbx_arc}" "${_mbx_sha256}" || true
  fi
fi

if [ -x "${_mbx_bin}" ] && [ -x "${_mbx_shim_dir}/cargo" ]; then
  export MBX_CACHE_DIR="${_mbx_root}/cache"
  export MBX_SHIMS_DIR="${_mbx_root}/shims/${_mbx_proj_slug}"
  export MBX_SHARE_WORKSPACE_ROOT=true
  export MBX_SHARE_OUT_DIR=true
  export MBX_RESTORE_HARDLINK=true
  export MBX_STORE_HARDLINK=true
  export MBX_INCREMENTAL=false
  export MBX_LEARNED_INCREMENTAL=false
  export MBX_SHARED_INCREMENTAL=false
  export MBX_CACHE_LINKS=true
  export MBX_CC=true
  export MBX_SCHEDULER=true
  export MBX_SCHEDULER_CPUS="${MBX_CPUS:-${ZED_MBX_CPUS:-2}}"
  export MBX_SCHEDULER_MEMORY="${MBX_MEMORY:-${ZED_MBX_MEMORY:-3.5GiB}}"
  export MBX_SCHEDULER_PRESSURE=true
  export MBX_SCHEDULER_TESTS=true
  export MBX_GC_AUTO=true
  export MBX_GC_MAX_TOTAL_SIZE="${MBX_MAX_SIZE:-${ZED_MBX_MAX_SIZE:-4GiB}}"
  export MBX_GC_MIN_FREE_SIZE="${MBX_MIN_FREE:-${ZED_MBX_MIN_FREE:-4GiB}}"
  export MBX_GC_INTERVAL=1m
  export MBX_TARGET_SEED=true
  export MBX_TARGET_VIEWS=true
  export MBX_TARGET_LANES=true
  export MBX_TARGET_MAX_EXECUTABLE_BUILDS=1
  export MBX_TARGET_PRUNE_OUTDATED_DEPENDENCIES=true
  export MBX_DISPLAY=plain
  export CARGO_BUILD_JOBS="${MBX_CPUS:-${ZED_MBX_CPUS:-2}}"
  # Let mbx manage per-workspace target views under MBX_CACHE_DIR/targets so
  # multiple projects and sibling checkouts stay isolated without thrashing.
  unset CARGO_TARGET_DIR
  case ":${PATH}:" in
    *":${_mbx_shim_dir}:"*) ;;
    *) export PATH="${_mbx_shim_dir}:${_mbx_root}/bin:${PATH}" ;;
  esac
  mbx_cargo() { cargo "$@"; }
  mbx_reserve_run() {
    local mem="$1"; shift
    "${_mbx_bin}" reserve --memory "${mem}" --cpus 1 -- "$@"
  }
  zed_cargo() { mbx_cargo "$@"; }
  zed_reserve_run() { mbx_reserve_run "$@"; }
  echo "sandbox mbx env [project=${_mbx_proj_slug}]: mbx active ($("${_mbx_bin}" --version), cache=${MBX_CACHE_DIR}, mem=${MBX_SCHEDULER_MEMORY}, cpus=${MBX_SCHEDULER_CPUS}, gc=${MBX_GC_MAX_TOTAL_SIZE})"
else
  # Fail-safe multi-project fallback: per-project CARGO_TARGET_DIR + ONE machine-wide RAM flock.
  export CARGO_BUILD_JOBS=1
  export CARGO_TARGET_DIR="${_mbx_shared_root}/.shared_target_${_mbx_proj_slug}"
  mbx_cargo() { flock "${_mbx_root}/build.lock" cargo "$@"; }
  mbx_reserve_run() {
    shift
    flock "${_mbx_root}/build.lock" "$@"
  }
  zed_cargo() { mbx_cargo "$@"; }
  zed_reserve_run() { mbx_reserve_run "$@"; }
  echo "sandbox mbx env [project=${_mbx_proj_slug}]: mbx unavailable, fallback flock + CARGO_TARGET_DIR=${CARGO_TARGET_DIR}"
fi
