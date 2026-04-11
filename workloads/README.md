# ClawVM Workload Scripts

Scripts for generating real traces against a live OpenClaw/Claude Code instance.

## Workloads

### 1. `lifecycle_exercise.py`
Drives a multi-turn agent session designed to trigger lifecycle edges:
compaction, reset, tool re-execution, and dirty-page accumulation.
Produces traces that exercise all six ClawVM fault types.

### 2. `trace_collector.py`
Collects and packages traces from a completed session for replay analysis.
Reads `.claude/clawvm/` state files and transcript JSONL, normalizes them,
and runs the replay pipeline.

## Usage

```bash
# 1. Install hooks into the target project:
python3 ../openclaw_hooks/install.py /path/to/project

# 2. Run a workload session (via Claude Code CLI):
claude --session-id clawvm_workload_1 < workloads/lifecycle_exercise.txt

# 3. Collect and analyze traces:
python3 workloads/trace_collector.py /path/to/project clawvm_workload_1
```
