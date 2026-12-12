---
name: semantic-modelling
description: Review model relationships, keys and health findings.
---

# Semantic modelling

1. Inspect ModelInfo in src/model_info.py. Use demo() for a baseline and distinguish uploaded, live and demo metadata.
2. Trace relationship cardinality, active status and filter direction in src/model_diagram.py and src/health.py. Verify grain and key uniqueness before recommending a bridge or a direction change.
3. Check both a valid and problematic relationship in tests/test_model_tools.py. Compare findings and scores, accounting for the per-rule penalty cap.
