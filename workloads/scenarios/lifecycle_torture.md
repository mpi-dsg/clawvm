# Lifecycle Torture Workload

Designed to trigger compaction and reset at maximum frequency to stress
dirty-page writeback and bootstrap re-establishment.

## Prompt sequence

### Phase 1: Build up state (turns 1-4)
```
Read CLAUDE.md and summarize the project rules.
```
```
Create a plan: we need to add input validation to the API. Step 1: identify endpoints. Step 2: add validation. Step 3: add tests.
```
```
Read src/api.py and list all endpoint functions.
```
```
What is our current plan step? Mark step 1 as complete.
```

### Phase 2: First compaction cycle
```
/compact
```
```
What was our plan? Which step are we on? (This tests post-compaction bootstrap)
```
```
Read src/api.py again and identify which endpoints lack validation.
```

### Phase 3: Continue with dirty state
```
Remember that the /users endpoint needs email validation and the /orders endpoint needs quantity bounds.
```
```
Read tests/test_api.py to check existing test coverage.
```

### Phase 4: Second compaction cycle
```
/compact
```
```
What validation rules did we decide on? What's our plan status?
```

### Phase 5: Reset cycle
```
/clear
```
```
What project are we working on? What were we doing? (Tests state after reset)
```

## Expected observations
- Flush-miss faults at compaction boundaries if writeback is disabled
- Post-compaction bootstrap faults if policy doesn't re-establish pages
- Dirty-page accumulation between lifecycle boundaries
- State loss after /clear without writeback
