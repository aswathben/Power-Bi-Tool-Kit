---
name: pbix-analyser
description: Extract report pages, visuals and filters from PBIX files.
---

# PBIX analysis

1. Follow build_report_summaries in app_pages/pbix_analyser.py into src/report.py. Check src/visuals.py for visual containers and src/filters.py for filter scope.
2. Keep report layout results available when model metadata is unavailable. Distinguish missing metadata from a verified empty result.
3. Compare page and visual counts for a synthetic report in single and multiple file paths. Check hidden visuals, duplicated names and report attribution in exports.
