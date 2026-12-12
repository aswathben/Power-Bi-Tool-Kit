---
name: testing-debugging
description: Reproduce toolkit failures and add regression tests.
---

# Testing and debugging

1. Record the page, input type and interaction sequence. Reduce the issue to a synthetic fixture and identify the first failing layer.
2. Use python -m unittest tests.test_app.AppTests.test_pages_open for navigation. For logic run the relevant tests.test_model_tools, tests.test_utilities, tests.test_migrator or tests.test_qlik module with python -m unittest.
3. Confirm the regression fails before the fix when practical. Rerun it after the fix and widen coverage for shared code. Separate missing fixtures or credentials from code failures.
