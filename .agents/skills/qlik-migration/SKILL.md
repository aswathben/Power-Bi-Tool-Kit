---
name: qlik-migration
description: Convert Qlik Sense scripts and app exports into PBIP.
---

# Qlik migration

1. Trace migrate_qlik in src/qlik/pipeline.py. Inspect src/qlik/reader.py for app inputs, src/qlik/script.py for loads and src/qlik/expr.py for expressions.
2. Check field aliases, optional data files and unsupported set analysis. Report unresolved mappings explicitly.
3. Use tests/test_qlik.py for isolated examples. Run tests/test_migrator.py too when changing shared packaging or validation. Inspect generated project references.
