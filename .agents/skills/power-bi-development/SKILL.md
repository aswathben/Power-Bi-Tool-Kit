---
name: power-bi-development
description: Add toolkit pages and connect shared Python modules.
---

# Power BI development

1. Trace the closest st.Page entry in app.py to its page and imports. Identify input, transformation and expected output.
2. Register new pages under the matching sidebar group. Reuse src/ui.py and keep transformations independently testable. For model-backed pages check src/model_source.py before adding a second uploader.
3. Update tests/test_app.py page coverage and exercise an empty input and a populated example.
