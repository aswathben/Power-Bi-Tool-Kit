---
name: sql-expert
description: Format, explain and translate SQL across dialects.
---

# SQL utilities

1. Inspect app_pages/sql_utility.py and src/sql_tools.py. Confirm source dialect and intended target. The formatter defaults to T-SQL.
2. Use format_sql for rendering and explain_sql for statement analysis. Preserve aliases, quoted names, null handling and join predicates. Flag unsupported translations.
3. Test CTEs, window functions and malformed input in tests/test_utilities.py. Reparse formatted output in the target dialect. Distinguish syntax validation from database execution.
