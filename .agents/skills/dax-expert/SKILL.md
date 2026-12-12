---
name: dax-expert
description: Review DAX measures, formatting and dependency analysis.
---

# DAX review

1. Identify the intended result at detail and total level. Trace references through src/dax.py and app_pages/dax_dependencies.py. Check filter context, row context and inactive relationships.
2. For formatting use src/dax_tools.py. Preserve quoted identifiers, comments and literals. Test nested calls and repeated formatting in tests/test_utilities.py.
3. For calculation changes compare zero, blank and filtered results. Explain any change to division behaviour. Separate predicted results from measurements in a DAX engine.
