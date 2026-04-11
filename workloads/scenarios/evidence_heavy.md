# Evidence-Heavy Workload

Designed to trigger evidence page churn and potential duplicate tool calls.

## Prompt sequence (paste into Claude Code session)

### Phase 1: Establish state (turns 1-5)
```
Read the file src/main.py and summarize its structure.
```
```
Read the file src/utils.py and list all functions.
```
```
Read the file src/config.py and extract all configuration keys.
```
```
Read the file tests/test_main.py and count the test cases.
```
```
Read the file README.md and summarize the project purpose.
```

### Phase 2: Cross-reference (turns 6-10, should re-read some files)
```
Looking at src/main.py again, which functions from src/utils.py does it import?
```
```
Check if src/config.py has keys referenced in src/main.py.
```
```
Re-read tests/test_main.py - does it cover all functions in src/main.py?
```
```
Look at src/utils.py again and check for any unused functions.
```
```
Read src/main.py one more time and list all error handling patterns.
```

### Phase 3: Post-compaction verification (after /compact)
```
/compact
```
```
What were the configuration keys we found in src/config.py earlier?
```
```
Which functions from src/utils.py were unused?
```

## Expected observations
- Duplicate tool faults when re-reading files with identical arguments
- Evidence pages accumulating (one per unique file read)
- Post-compaction: bootstrap pages re-established, evidence needs refetch
