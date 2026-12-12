# Power BI Tool KIT

Work from the directory containing this file. The separate app.py in the parent workspace serves a different application.

- Start the local toolkit with `.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8502` when that port is free. Use the active Python interpreter if the environment lives elsewhere.
- Keep navigation in app.py, interactive pages in app_pages/ and reusable logic in src/. Follow the nearest existing page for shared UI and state conventions.
- For a matching workflow, consult .agents/skills/<name>/SKILL.md. If skills are unavailable in the current session, read the relevant file directly. Use the narrowest relevant guidance.
- Use demo models or synthetic fixtures for reproducible checks. Keep credentials, private reports and generated customer exports out of Git.
- Run focused unittest modules for changes. For broad changes use `.venv/bin/python -m unittest discover -s tests`. Report what ran and any unverified live behaviour.

## Choose a skill

| Task | Skill |
| --- | --- |
| Page architecture and feature wiring | power-bi-development |
| Widgets, reruns and caching | developing-with-streamlit |
| Visual design and accessibility | ui-ux-design |
| Report metadata and visual extraction | pbix-analyser |
| Relationships and model structure | semantic-modelling |
| DAX formulas and dependencies | dax-expert |
| SQL formatting and explanation | sql-expert |
| Workbook conversion | tableau-migration |
| Qlik scripts and app conversion | qlik-migration |
| Cloud workspaces and monitoring | fabric-integration |
| Regression tests and diagnosis | testing-debugging |
| Git review and publication | github-management |
