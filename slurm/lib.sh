# Shared helpers for the GPU steps. Sourced by the .sbatch files.
# shellcheck shell=bash
set -euo pipefail
REPO="${SLURM_SUBMIT_DIR:?run through bin/submit from the repo root}"
# shellcheck disable=SC1091
source "$REPO/config.env"

# Watchdog. A node whose scratch mount hangs leaves every process in uninterruptible I/O with
# zero CPU until the time limit (Dec 16: 4 jobs on n0120/n0125, 8 h each, ~750 SU). Healthy GPU
# jobs always burn CPU (model load, compile, tokenizing, vLLM scheduler). If this job gains less
# than RD_WATCHDOG_CPU CPU-seconds in an RD_WATCHDOG_MIN-minute window, cancel it; the next chain
# link or a resubmit redoes the work.
# On a stuck node the watchdog itself must not touch shared filesystems (Dec 17, n0122: v1 hung
# twice, likely on a $PATH lookup through /global/home or /global/software, or a /proc read of a
# stuck process). So: bash builtins plus absolute /usr/bin commands only, and the CPU total comes
# from the job's cgroup (one kernel file; counts every process the job ever ran).

# Microseconds of CPU used by the whole job so far (cgroup v2 cpu.stat), or empty if unavailable.
job_cpu_usec() {
  local line dir="" k v
  while IFS= read -r line; do
    [[ "$line" == 0::*job_* ]] || continue
    dir="${line#0::}"; dir="/sys/fs/cgroup${dir%%/step_*}"; break
  done < /proc/self/cgroup
  [[ -n "$dir" && -r "$dir/cpu.stat" ]] || return 0
  while read -r k v; do
    [[ "$k" == usage_usec ]] && { echo "$v"; return 0; }
  done < "$dir/cpu.stat"
}

# Fallback: CPU (usec) of the live process tree under pid $1 excluding the subtree at pid $2,
# with each process's reaped children. Reads every /proc/<pid>/stat, so less safe than cgroup.
job_tree_usec() {
  local f line rest tck
  local -a a
  tck=$(/usr/bin/getconf CLK_TCK 2>/dev/null || echo 100)
  for f in /proc/[0-9]*/stat; do
    { read -r line < "$f"; } 2>/dev/null || continue   # process may have exited
    rest=${line##*) }; read -r -a a <<< "$rest"
    f=${f#/proc/}; echo "${f%/stat} ${a[1]} $(( a[11] + a[12] + a[13] + a[14] ))"
  done | /usr/bin/awk -v root="$1" -v skip="$2" -v tck="$tck" '
    { par[$1] = $2; t[$1] = $3 }
    END {
      for (p in par) {
        q = p; n = 0
        while (q != root && q != skip && (q in par) && q > 1 && n++ < 100) q = par[q]
        if (q == root) s += t[p]
      }
      printf "%d\n", s * 1000000 / tck
    }'
}

start_watchdog() {
  local win="${RD_WATCHDOG_MIN:-20}" need="${RD_WATCHDOG_CPU:-30}"
  (( win > 0 )) || return 0
  local root=$$ id="${SLURM_JOB_ID:-}" mode=cgroup
  [[ -n "$id" ]] || return 0
  # never $SLURM_JOB_ID alone: on an array's highest task it is the master ID (whole array)
  [[ -n "${SLURM_ARRAY_JOB_ID:-}" ]] && id="${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}"
  [[ -n "$(job_cpu_usec)" ]] || mode=proc
  echo "watchdog: on ($mode), cancels $id if under ${need} CPU-s in any ${win} min"
  (
    set +e
    PATH=/usr/bin:/bin
    me=$BASHPID
    cpu() { if [[ $mode == cgroup ]]; then job_cpu_usec; else job_tree_usec "$root" "$me"; fi; }
    last=$(cpu)
    while /usr/bin/sleep $(( win * 60 )); do
      kill -0 "$root" 2>/dev/null || exit 0
      now=$(cpu); gain=$(( ${now:-0} - ${last:-0} )); last=$now
      if (( gain >= 0 && gain < need * 1000000 )); then
        /usr/bin/scancel "$id"
        echo "watchdog: $(( gain / 1000000 )) CPU-s in $win min on ${HOSTNAME%%.*}: cancelled $id" \
             "(likely hung I/O on this node; add it to RD_EXCLUDE_NODES)" >&2
        exit 0
      fi
    done
  ) < /dev/null &
  disown
}
start_watchdog

# shellcheck disable=SC1091
source "$RD_VENV/bin/activate"
mkdir -p "$RD_ROOT/logs" "$HF_HOME" "$VLLM_CACHE_ROOT"
echo "job=$SLURM_JOB_ID node=$(hostname) start=$(date -Is) profile=${RD_GPU_PROFILE:-} model=${RD_MODEL:-}"
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || true

model_tag() { echo "$1" | awk -F/ '{print tolower($NF)}'; }

n_gpus() { echo "${CUDA_VISIBLE_DEVICES:-0}" | tr ',' '\n' | wc -l; }

# start_vllm <model>  -> sets RD_BASE_URL, VLLM_PID; logs to $RD_ROOT/logs/vllm_<job>_<task>.log
start_vllm() {
  local model="$1"
  local tp; tp="$(n_gpus)"
  local port=$(( 20000 + (${SLURM_JOB_ID:-0} + ${SLURM_ARRAY_TASK_ID:-0}) % 20000 ))
  export RD_BASE_URL="http://127.0.0.1:${port}/v1"
  VLLM_LOG="$RD_ROOT/logs/vllm_${SLURM_JOB_ID}_${SLURM_ARRAY_TASK_ID:-0}.log"
  echo "starting vLLM: $model tp=$tp port=$port log=$VLLM_LOG"
  # Triton JIT cache on node-local disk: the default (~/.triton, NFS home) is shared by
  # concurrent workers and jobs.
  export TRITON_CACHE_DIR="${TRITON_CACHE_DIR:-${TMPDIR:-/tmp}/triton-${USER}-${SLURM_JOB_ID:-0}}"
  mkdir -p "$TRITON_CACHE_DIR"
  # vLLM's custom all-reduce (direct GPU-to-GPU over PCIe) hung startup on some A5000 pairs
  # (Dec 10, 3 of 6 tp=2 starts); NCCL via host memory is safe and nearly as fast here.
  local car=()
  if (( tp > 1 )) && [[ "${RD_CUSTOM_ALLREDUCE:-0}" != 1 ]]; then car=(--disable-custom-all-reduce); fi
  # Only long-stable flags here; version-specific ones go in RD_VLLM_EXTRA_ARGS.
  # shellcheck disable=SC2086
  PYTHONFAULTHANDLER=1 vllm serve "$model" --served-model-name riskdiff --host 127.0.0.1 --port "$port" \
    --tensor-parallel-size "$tp" --max-model-len "$RD_MAX_MODEL_LEN" \
    --gpu-memory-utilization "$RD_GPU_MEM_UTIL" --max-num-seqs 256 "${car[@]+"${car[@]}"}" $RD_VLLM_EXTRA_ARGS > "$VLLM_LOG" 2>&1 &
  VLLM_PID=$!
  trap 'stop_vllm' EXIT
  local i
  for i in $(seq 1 240); do   # up to 40 min: first load reads ~35 GB from scratch
    if curl -sf "http://127.0.0.1:${port}/health" >/dev/null; then echo "vLLM ready $(date -Is)"; return 0; fi
    if ! kill -0 "$VLLM_PID" 2>/dev/null; then echo "vLLM died during startup:"; tail -60 "$VLLM_LOG"; return 1; fi
    if (( i == 150 )); then dump_vllm_stacks; fi   # 25 min: record where startup is stuck
    sleep 10
  done
  echo "vLLM did not become ready in time"; dump_vllm_stacks; tail -60 "$VLLM_LOG"; return 1
}

# Python stacks of every vLLM process (py-spy), to diagnose startup hangs.
dump_vllm_stacks() {
  command -v py-spy >/dev/null || { echo "py-spy not installed; no stack dump"; return 0; }
  local p
  for p in $(pgrep -u "$USER" -f "vllm|VLLM|EngineCore|Worker" || true); do
    echo "=== py-spy dump pid=$p $(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | cut -c1-120)"
    timeout 60 py-spy dump --pid "$p" 2>&1 || true
  done
  nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv || true
}

stop_vllm() {
  if [[ -n "${VLLM_PID:-}" ]] && kill -0 "$VLLM_PID" 2>/dev/null; then
    kill "$VLLM_PID"; sleep 5; kill -9 "$VLLM_PID" 2>/dev/null || true
  fi
  rebalance_throttle || true
}

# Slurm sometimes leaves array tasks pending on "JobArrayTaskLimit" with fewer tasks running
# than the throttle allows. On exit, reset the throttle of every released (not Dependency)
# pending array of this step so the step as a whole runs RD_MAX_PARALLEL GPUs again.
rebalance_throttle() {
  [[ -n "${SLURM_ARRAY_JOB_ID:-}" && -n "${SLURM_JOB_NAME:-}" ]] || return 0
  local per cap others free me j mine pend give
  me="${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}"
  per=$(n_gpus); cap=$(( ${RD_MAX_PARALLEL:-6} / per )); (( cap < 1 )) && cap=1
  others=$(squeue -u "$USER" -t R -h -o "%i" -n "$SLURM_JOB_NAME" | grep -vc "^${me}\$" || true)
  free=$(( cap - others )); (( free > 0 )) || return 0
  # oldest released array first, so the free slots are not handed out twice
  for j in $(squeue -u "$USER" -t PD -h -o "%F %r" -n "$SLURM_JOB_NAME" | awk '$2 != "Dependency" {print $1}' | sort -un); do
    mine=$(squeue -u "$USER" -t R -h -o "%F %i" -n "$SLURM_JOB_NAME" | awk -v j="$j" -v me="$me" '$1 == j && $2 != me' | wc -l)
    pend=$(squeue -u "$USER" -t PD -h -r -o "%F" -n "$SLURM_JOB_NAME" | awk -v j="$j" '$1 == j' | wc -l)
    give=$(( pend < free ? pend : free ))
    (( mine + give > 0 )) || continue   # a throttle of 0 means "unlimited" to Slurm
    echo "rebalance: array $j throttle -> $(( mine + give ))"
    scontrol update JobId="$j" ArrayTaskThrottle=$(( mine + give )) || true
    free=$(( free - give ))
  done
}

# Seconds left in this job minus a 15 min safety margin, for --stop-after. Prints -1 when under
# 25 min remain: too little to start a new input (extract.py exits at once on a negative value).
budget_seconds() {
  # Query this task, not $SLURM_JOB_ID: on an array's highest task that equals the array's
  # master ID, and squeue -j would list every queued task of the array (one line each).
  local id="$SLURM_JOB_ID"
  [[ -n "${SLURM_ARRAY_JOB_ID:-}" ]] && id="${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}"
  local left; left="$(squeue -h -j "$id" -o %L 2>/dev/null || echo "")"
  python3 - "$left" <<'PY'
import sys
lines = sys.argv[1].split()
s = lines[0] if lines else ""
days = 0
try:
    if "-" in s:
        d, s = s.split("-", 1); days = int(d)
    parts = [int(x) for x in s.split(":")] if s else []
except ValueError:
    parts = []  # unparseable: no budget (0) rather than crash the job
    days = 0
while len(parts) < 3:
    parts.insert(0, 0)
h, m, sec = parts[-3:]
total = days * 86400 + h * 3600 + m * 60 + sec
print(0 if not total else (total - 900 if total - 900 >= 600 else -1))
PY
}

# chain_finish: call when the whole step is complete. In a chained submission (bin/submit
# --chain), cancels this step's links that are still waiting, so they don't start for nothing.
chain_finish() {
  if [[ "${RD_CHAIN:-0}" == 1 ]]; then
    echo "step complete: cancelling remaining pending links of $SLURM_JOB_NAME"
    scancel -u "$USER" --state=PENDING --name "$SLURM_JOB_NAME" || true
  fi
}
