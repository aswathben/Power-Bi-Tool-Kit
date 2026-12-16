"""Project editor exercises. Examples are excerpts except where stated."""
from src.skill_definition import POWER, Skill


def project(topic, title, goal, steps, result, example):
    return Skill(POWER, title, goal, "project_view", "TMDL · PBIR · PBIP",
                 steps, result, topic, example)


PROJECT_SKILLS = (
    project("PBIR", "Set page order and landing page", "Control which report page opens first.", (
        "Open the demo project. In PBIR, match each page.json name to its displayName.",
        "In definition/pages/pages.json reorder the existing IDs and choose a visible activePageName. The example uses placeholder IDs.",
        "Keep every page ID exactly once. Run the report check and reopen a copy in Desktop to confirm page order and selection.",
    ), "An ordered list of pages and a verified landing page.",
    '{"pageOrder": ["summary", "detail"], "activePageName": "summary"}'),
    project("PBIR", "Rename a report page", "Change a tab label while preserving the page identity.", (
        "Locate the page by its displayName in definition/pages. Record its internal name and folder.",
        "Edit only displayName in page.json. Retain the schema, dimensions, internal name and other settings.",
        "Review Changes and test navigation buttons, bookmarks and any manually entered labels in Desktop.",
    ), "A page rename with stable identifiers and tested navigation.",
    '{"name": "sales01", "displayName": "Regional sales"}'),
    project("PBIR", "Align visual containers", "Detect visual clipping and align two charts on a report canvas.", (
        "Read the page width and height. Choose two ungrouped visual.json files from the same page.",
        "Compare their position objects. For a 1280-wide canvas, use x values 24 and 652 with width 604 for a 24-unit gap.",
        "Preserve each visual’s tabOrder and z. Confirm the right edge is 1256 and inspect titles and labels in Desktop.",
    ), "Two aligned visuals with equal outside margins.",
    '{"position": {"x": 24, "y": 80, "width": 604, "height": 320, "z": 0, "tabOrder": 0}}'),
    project("PBIR", "Trace report filter scope", "Find why a visual shows fewer rows than expected.", (
        "Inspect filterConfig.filters in report.json, the affected page.json and visual.json.",
        "Record each field, condition and scope. Also inspect slicers and interactions in Desktop.",
        "On a copy, clear one condition at a time and record the result. Restore the filter before testing the next one.",
    ), "A filter inventory with the condition responsible for the difference.",
    "report.json   → Year = 2025\npage.json     → Region = West\nvisual.json   → Channel = Retail"),
    project("PBIR", "Check report JSON changes", "Separate JSON errors from schema and rendering issues.", (
        "Choose the demo report and record the original page dimensions and schema URI.",
        "Edit one page size in a copy. In PBIR run Check all report files and note any schema versions that were skipped.",
        "Review the diff and confirm the visual bounds and rendering in Desktop. A JSON parse alone cannot confirm layout.",
    ), "A validation log covering syntax, schema coverage and visual review.",
    '{"displayOption": "FitToWidth", "height": 720, "width": 1280}'),
    project("PBIP", "Map a Power BI project", "Follow the project entry point to its report and semantic model.", (
        "Open a demo or uploaded project in PBIP · whole project. Locate the root .pbip file.",
        "Read artifacts and follow the report path to definition.pbir. Identify whether the model reference is local or remote.",
        "For a local model, resolve the relative path and check for definition.pbism plus the model definition. Record any missing files.",
    ), "A project map with a verified report-to-model reference.",
    "Sales.pbip\nSales.Report/definition.pbir\nSales.SemanticModel/definition.pbism\nSales.SemanticModel/definition/model.tmdl"),
    project("PBIP", "Repair a local model path", "Reconnect a report after a semantic model folder moves.", (
        "Work on a project copy with a byPath reference. Leave remote byConnection references unchanged.",
        "Resolve the path from the report folder. Update the datasetReference in definition.pbir to match the exact sibling folder name.",
        "Check the destination contains definition.pbism. Reopen the root .pbip and verify a visual that uses the model.",
    ), "A working local model link and a rendering check.",
    '{"datasetReference": {"byPath": {"path": "../Sales.SemanticModel"}}}'),
    project("PBIP", "Prepare a project for Git", "Keep machine-specific settings and local caches out of a project review.", (
        "Review the project tree for local state and inspect model expressions for sensitive values.",
        "Compare the root .gitignore with the two patterns below. Review already tracked files separately because ignore rules do not untrack them.",
        "Inspect the pending file list and verify report, model and shared metadata remain available. Keep private exports outside the repository.",
    ), "A reviewed project file list and local exclusions.",
    "**/.pbi/localSettings.json\n**/.pbi/cache.abf"),
    project("PBIP", "Review a project change set", "Distinguish intended edits from incidental file changes.", (
        "Start with a copy of the demo project. Change one page label and save it.",
        "Open Changes and compare paths, additions and deletions against the expected edit. Check any model changes separately.",
        "Download the complete project when deletions matter. An archive containing only edited files cannot represent a removed file.",
    ), "A change summary with affected objects and validation steps.",
    "Expected  One page.json displayName edit\nCheck     No model or visual identity changes\nVerify    Open the renamed tab in Desktop"),
    project("PBIP", "Test a PBIX conversion", "Check how faithfully a converted project reproduces a report.", (
        "Record page names, key visuals and two measure totals from the source PBIX before conversion.",
        "Load the file in Project files. Check generated partitions for missing sources and compare the model and visual inventories.",
        "Download and extract the whole project to a separate folder. Open the .pbip in Desktop and compare the same filters and totals.",
    ), "A conversion checklist that identifies missing sources and rendering differences.",
    "Check              Original   Converted\nPage count         3          3\nSales for January  1200       1200\nSlicer behaviour   West       Verify"),
    project("TMDL", "Define a formatted measure", "Add a DAX measure inside an existing TMDL table.", (
        "Find a table with a numeric Amount column. Adapt the names to your model.",
        "Insert the measure under the existing table using tabs. Preserve other objects and existing lineage tags.",
        "Check for duplicate measures with Model check. Verify two rows of 20 and 30 produce 50.00 in Desktop.",
    ), "A formatted measure and a known-total check.",
    "table Sales\n\tmeasure 'Gross Sales' = SUM(Sales[Amount])\n\t\tformatString: #,0.00"),
    project("TMDL", "Organise measure display folders", "Document a measure and group it in the field list.", (
        "Locate the existing measure in definition/tables and preserve its formula and lineage tag.",
        "Place a description directly above the measure and indent displayFolder one level below it.",
        "Review Changes and confirm the folder and description in Desktop. Compare the measure value before and after.",
    ), "A documented measure in a named display folder.",
    "table Sales\n\t/// Revenue after discounts\n\tmeasure Revenue = SUM(Sales[NetAmount])\n\t\tdisplayFolder: Finance"),
    project("TMDL", "Inspect relationship definitions", "Verify relationship endpoints and inactive date roles.", (
        "Open relationships.tmdl and match both column references against the table files.",
        "Check data types and lookup key uniqueness in the data. Preserve the existing relationship identifier when editing.",
        "Run Model check and validate a shipping-date measure in Desktop using a transaction shipped after its order month.",
    ), "An endpoint audit and an inactive relationship test.",
    "relationship 9f53c86a-4183-4db6-8889-e3757beedbb4\n\tisActive: false\n\tfromColumn: Sales.ShipDate\n\ttoColumn: Calendar.DateKey"),
    project("TMDL", "Map source columns", "Separate a model column label from its source field.", (
        "Inspect the final Power Query output and locate the corresponding column inside the table definition.",
        "Compare sourceColumn with the source field and confirm the dataType matches the values. Keep text identifiers as strings.",
        "Validate with an ID such as 0012. Check that leading zeroes survive loading and that the field is not summed.",
    ), "A source mapping with a leading-zero test.",
    "table Sales\n\tcolumn 'Order Code'\n\t\tdataType: string\n\t\tsummarizeBy: none\n\t\tsourceColumn: order_code"),
    project("TMDL", "Test an import partition", "Use an inline Power Query table to isolate a model issue.", (
        "In a disposable test model, inspect the partition mode and M source. Keep the production query intact.",
        "Use the example for a small TestSales table. If adding a new table, include its reference in model.tmdl.",
        "Load the test model in Desktop. Verify two rows and a sum of 50 before comparing with the original source.",
    ), "A reproducible two-row partition for model testing.",
    "table TestSales\n\tcolumn Amount\n\t\tdataType: int64\n\t\tsourceColumn: Amount\n\tpartition TestSales = m\n\t\tmode: import\n\t\tsource =\n\t\t\t\t#table(type table [Amount = Int64.Type], {{20}, {30}})"),
)
