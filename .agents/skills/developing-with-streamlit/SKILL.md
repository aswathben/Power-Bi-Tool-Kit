---
name: developing-with-streamlit
description: Build widgets and diagnose Streamlit reruns or caching.
---

# Streamlit development

1. Trace page.run() in app.py and the selected page. Reproduce the interaction across two reruns before changing state handling.
2. Give widgets stable page-specific keys. In src/model_source.py distinguish session selections from cached data. Include input identity in cache keys and isolate private user data.
3. For version-specific guidance locate the Streamlit package with python -c "import streamlit; print(streamlit.__file__)". Consult its bundled .agents/skills/developing-with-streamlit/SKILL.md when present. Otherwise inspect installed signatures.
4. Exercise the interaction with AppTest and check that changing files clears stale results.
