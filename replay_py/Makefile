PYTHON ?= python3
OUT ?= ./runs/prelim_make
BUDGETS ?= 180,240
POLICIES ?= retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3

.PHONY: prelim tier1 tier2 discover ingest replay mem2act

prelim:
	$(PYTHON) run_preliminary_suite.py --out-root $(OUT) --budgets $(BUDGETS) --policies $(POLICIES)

tier1:
	$(PYTHON) generate_tier1.py --out-dir $(OUT)/tier1 --trace-prefix trace_tier1_make
	$(PYTHON) run_tier1.py --traces-dir $(OUT)/tier1 --out-report $(OUT)/tier1/tier1.report.json --write-case-metrics

tier2:
	$(PYTHON) generate_tier2.py --out-dir $(OUT)/tier2/workloads
	$(PYTHON) run_tier2.py --workloads-dir $(OUT)/tier2/workloads --out-dir $(OUT)/tier2/results

discover:
	$(PYTHON) discover_openclaw_state.py --require-sessions --require-jsonl

ingest:
	@echo "Usage: make ingest OPENCLAW_ROOT=/path TRACE_ID=trace_real"
	$(PYTHON) ingest_openclaw.py --openclaw-root $(OPENCLAW_ROOT) --trace-id $(TRACE_ID) --out-events $(OUT)/$(TRACE_ID).events.jsonl --out-manifest $(OUT)/$(TRACE_ID).manifest.json

replay:
	@echo "Usage: make replay EVENTS=path/to/events.jsonl"
	$(PYTHON) run_replay.py --events $(EVENTS) --out $(OUT)/replay.metrics.json

mem2act:
	@echo "Usage: make mem2act MEM2ACT_INPUT=path/to/tasks.jsonl TRACE_ID=trace_mem2act"
	$(PYTHON) mem2act_adapter.py --input $(MEM2ACT_INPUT) --out-prefix $(OUT)/$(TRACE_ID) --trace-id $(TRACE_ID)
