---
name: tableau-migration
description: Convert Tableau TWB and TWBX workbooks to PBIP.
---

# Tableau migration

1. Trace src/migrator/pipeline.py from parse_workbook through convert, build_project and validate. Locate the first stage where the expected field or visual disappears.
2. Keep workbook parsing separate from translation. Surface unsupported calculations for review and preserve user overrides.
3. Exercise tests/test_migrator.py with a minimal workbook. Inspect generated file references and migration warnings. Compare a filtered total when source and target engines are available.
