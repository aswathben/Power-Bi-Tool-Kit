# Power BI toolkit

**Analyse · Fix · Migrate · Monitor** Power BI reports from one Streamlit app.

Upload a `.pbix`, connect to your Fabric / Power BI workspaces, or migrate from Tableau and Qlik Sense. The app
reviews the model, fixes common problems for you, shows the report as editable TMDL / PBIR / PBIP files, and keeps an eye
on refreshes, lineage and gateways.

Built for internal use at J&J.

---

## Contents

- [What's in the app](#whats-in-the-app)
- [Getting started](#getting-started)
- [Connecting to Fabric and Power BI](#connecting-to-fabric-and-power-bi)
- [Accelerators: Tableau and Qlik Sense](#accelerators-tableau-and-qlik-sense)
- [Privacy and security](#privacy-and-security)
- [Running the tests](#running-the-tests)
- [Project structure](#project-structure)
- [Known limitations](#known-limitations)
- [Dependencies](#dependencies)

---

## What's in the app

The left menu has five sections. Most analysis pages take a model from one of three places: an **uploaded PBIX**, a
**live model** loaded from the Workspaces page, or the built-in **demo model** (handy for trying things out).

Upload a PBIX once and every analysis page uses it. **Clear all** next to the file name removes it, with its results and
unsaved edits, so you can start with another file. Live models and your sign-in are kept.

### Accelerator

| Page | What it does |
|---|---|
| **Tableau to Power BI** | Converts `.twb` / `.twbx` workbooks into a PBIP project (TMDL model + PBIR report), with an assessment of what migrated and checks against Microsoft's schemas. |
| **Qlik Sense to Power BI** | The same for Qlik apps: load script → Power Query, expressions and set analysis → DAX, sheets → visuals, section access → row-level security. |

### PBIX analyser

| Page | What it does |
|---|---|
| **PBIX analyser** | The classic report: summary, tables, relationships, columns, DAX, pages, visuals, RLS, global search and Excel export, for one file or many. A **Modern view** button shows the same data as a red-and-grey dashboard. |
| **More detailed analysis** | Page-by-page and visual-by-visual detail, filter analysis, and side-by-side comparison of several reports. |
| **Modelling** | An interactive relationship diagram like Power BI's model view. Every relationship has its own colour, tables can be dragged, minimised or maximised, and clicking a line opens a side panel with the columns, cardinality and filter direction. |
| **TMDL · PBIR · PBIP** | The report as project files. Fold any block (collapse all, level 1, level 2), edit with Tab / Shift+Tab indenting, paste or upload your own files, check them against Microsoft's schemas, review every change in a red/green **Changes** tab, and download the PBIP as a zip. |
| **Health check** | A best-practice review with a score out of 100 and a to-do list: two-way and many-to-many relationships, unused inactive relationships, auto date tables, possibly unused columns and measures, missing format strings, risky DAX (IFERROR, `/`, FILTER over whole tables), hidden slicers, busy pages and "suspect for change" fields. The **Fix** tab applies one-click fixes (see below). |
| **DAX dependencies** | Pick a measure to see what it's built from and everything that uses it, down to the visuals, plus an impact list of what would break if you renamed it. |
| **Compare files** | What changed between two versions (for example dev and prod): tables, columns, measures (with a line-by-line DAX diff), relationships and pages. |
| **Documentation** | One-click model documentation (tables, columns, measures with DAX, relationships, security, pages) as HTML/PDF, Markdown or Excel. |

#### One-click fixes

From **Health check → Fix**, tick the findings to fix, preview the score before and after, review the diff of every
changed file, then download the fixed PBIP or open it in the TMDL · PBIR · PBIP editor to keep working. Each fix edits
only the lines it needs; everything else stays byte-for-byte the same.

| Impact | Fixes |
|---|---|
| **Safe** (pre-selected) | Add missing format strings, hide unused columns, delete inactive relationships nothing uses |
| **Review** (pre-selected) | Rewrite `a / b` and `IFERROR(a / b, x)` as `DIVIDE(a, b[, x])` when the formula is that simple |
| **Changes results** (off by default) | Two-way filters to single, remove auto date tables, remove unused columns or measures, unhide hidden slicers |

Things that need a person (many-to-many design, decimal keys and so on) are listed with guidance instead.

### Fabric & Power BI

These pages use your Fabric / Power BI sign-in (see [Connecting](#connecting-to-fabric-and-power-bi)).

| Page | What it does |
|---|---|
| **Workspaces** | Browse workspaces, item counts by type, reports, semantic models (with refresh history), and who has access. **Analyse this model** downloads a model's definition so the Modelling, Health check, DAX dependencies, Documentation and TMDL pages work on it without a PBIX. **Scan all workspaces** counts items across the tenant. |
| **Refresh monitor** | The last refresh of every semantic model in the workspaces you pick: failing now, failures in the last 24 hours, stale models and the slowest refreshes. |
| **Lineage** | Report → semantic model → dataflow / lakehouse → data source → gateway, drawn per workspace. |
| **Gateways & connections** | Every gateway and connection your account can see, with filters, breakdowns and CSV export. |

### Learn

Open **Skills catalogue** to search by task or filter by platform and topic. Use the PBIR, PBIP and TMDL
guides with the project editor. Choose **Fabric** or **All** for Python and PySpark practice notebooks.
Each notebook contains synthetic data and checks that run in the notebook environment. Use Python with
pandas for the Python exercises or a Spark session named `spark` for PySpark.

**Download matching skills** creates a ZIP with a `SKILL.md` guide for each match and an `.ipynb` file
for each notebook exercise. You can also download one notebook directly from its card.

### Utilities

| Page | What it does |
|---|---|
| **DAX** | Format DAX (SQLBI-style layout, width and style options), understand it (plain-English summary, step-by-step breakdown, functions used, things to check), and format every measure in a model at once. |
| **SQL** | Format SQL, convert between dialects (T-SQL / Fabric Warehouse, Snowflake, Databricks, Spark, PostgreSQL, MySQL, Oracle, BigQuery, Redshift, DuckDB), and understand a query step by step in the order the database runs it, with warnings for common mistakes. |

---

## Getting started

**You need:** Python 3.10 or newer (3.14 is what this project is developed with) and git.

```bash
git clone --recurse-submodules <this repository's URL>
cd "Power BI Tool KIT"
```

`--recurse-submodules` also downloads the Tableau sample workbooks (`samples/tableau/Example_Tableau`), which the
tests use. If you cloned without it, run `git submodule update --init`.

Create a virtual environment and install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
```

Start the app:

```bash
streamlit run app.py
```

It opens at http://localhost:8501. To try the analysis pages without a file, pick **Demo model** at the top of the page.

---

## Connecting to Fabric and Power BI

Open **Fabric & Power BI → Workspaces** and pick a sign-in method. The connection uses
[pyfabricops](https://github.com/alisonpezzott/pyfabricops) and is shared by all the Fabric pages.

| Method | When to use it |
|---|---|
| **Browser sign-in** | Running the app on your own machine. Opens the Microsoft sign-in page and uses your account. |
| **Service principal** | An Azure app registration. Your tenant admin must allow service principals to use Fabric APIs, and the app must be a member of each workspace. The secret is kept in memory only while the app runs. |
| **.env file** | Put `FAB_TENANT_ID`, `FAB_CLIENT_ID` and `FAB_CLIENT_SECRET` in a `.env` file in the project folder (it's in `.gitignore`, so it's never committed). |

Notes:
- **Analyse this model** needs Contributor access (or above) to the model, because that's what Fabric requires to
  download a definition.
- Lineage comes from the Power BI REST API. Dataflows Gen2, notebooks and pipelines don't report data sources there,
  so they can appear without inputs.

---

## Accelerators: Tableau and Qlik Sense

Both produce a PBIP project (TMDL model and PBIR report) in three layers:

| Layer | What it does |
|---|---|
| 1. Assess | Lists every item as Automated, Review or Manual, with the reason |
| 2. Convert | Writes Power Query, TMDL, DAX and PBIR. Formulas can be corrected in the app |
| 3. Validate | Checks the files against Microsoft's schemas and looks for broken references |

Formulas without a known DAX equivalent become blank placeholders with the original formula in the description. They
are never guessed. The checks can't open Power BI Desktop, so always open the project there, refresh it and compare
totals with the source tool.

### Tableau

Upload `.twb` or `.twbx` files.

**Not migrated:** colours, fonts and tooltips, data blending, stories, sets, most table calculations, data source
filters, value aliases, images, extensions, and data held only in a Tableau extract.

### Qlik Sense

**What to upload**
- **Best:** a zip of a `qlik app unbuild` folder (qlik-cli) or a `corectl unbuild` folder. This migrates the load
  script, master items, variables, sheets and charts. If you add the CSV or Excel files to the zip, column names, types
  and unique keys are read from them.
- **Load script only:** a `.qvs` file. This migrates the data model only.
- **`.qvf` file:** only the load script can be read from it.

**What is converted**
- **Load script → Power Query:** CSV/Excel files, SQL (SQL Server, PostgreSQL, MySQL, Oracle, Snowflake, otherwise
  ODBC), INLINE data, preceding loads, RESIDENT, WHERE, GROUP BY, LEFT/INNER JOIN, CONCATENATE, MAPPING LOAD with
  ApplyMap, DROP, RENAME and `$(variables)`.
- **Master calendars** made with AUTOGENERATE become a DAX `CALENDAR()` table.
- **Associations:** tables linked by shared field names become relationships. Synthetic keys and loops are reported
  but not created.
- **Expressions → DAX:** set analysis (`{<Field={...}>}`, `{1}`, `-=`, `*=`, searches, `$(=...)`), `TOTAL`, `Aggr()`
  inside an aggregation, and the common scalar, text and date functions.
- **Charts:** bar, line, combo, pie, table, pivot table, KPI, gauge, scatter, treemap and filter panes become Power BI
  visuals in the same layout.
- **QVD files:** if you add them to the zip or the "Data files" box, they're read offline and converted to Parquet
  (in the `Converted data` folder of the download; copy them into the data folder before refreshing). Without the QVD,
  the table is created empty and marked Manual.
- **Section access → row-level security:** a "Section access" role matches each person by sign-in email
  (`USERPRINCIPALNAME()`), and rows with a GROUP get one role per Azure AD group. After migrating, change DOMAIN\\name
  IDs to emails, check where Power BI and Qlik differ (several reduction fields, `*`), and test with *View as role*.
  OMIT (hiding fields) isn't migrated.

**Not migrated:** chart functions such as Above(), RowNo() and Rank(), alternate states, bookmarks, stories, maps,
containers, extensions and colours.

Samples are in `samples/qlik/`. The Sales Analysis sample includes its data, so you can refresh it in Power BI.

---

## Privacy and security

- **PBIX files** are processed in memory on the machine running the app and are never uploaded anywhere.
- **The DAX and SQL utilities, health check, fixes, formatter and editor** all run locally. Formulas, queries and
  model metadata are not sent to any outside service, including AI services.
- **The Fabric & Power BI pages** talk only to Microsoft's Fabric and Power BI APIs, with your own sign-in. Results
  are cached in memory for a few minutes.
- **Secrets:** a service principal secret entered in the app stays in memory while it runs. `.env` files are excluded
  from git.

---

## Running the tests

From the project folder, with the virtual environment active:

```bash
python -m unittest discover -s tests -t .
```

87 tests, about 2 seconds. They need no PBIX files, network or sign-in, and cover every page (with the demo model),
the health check and every fix, the TMDL / PBIR / PBIP conversion, compare, documentation, the DAX and SQL utilities,
the Tableau and Qlik migrators, and the Fabric pages against a fake tenant (`tests/test_new_pages.py` swaps pyfabricops
for canned responses).

---

## Project structure

```
Power BI Tool KIT/
├── app.py                      # Left menu, logo and sidebar style
├── assets/                     # Logo and icon
├── app_pages/
│   ├── tableau_migrator.py     # Accelerator: Tableau
│   ├── qlik_migrator.py        # Accelerator: Qlik Sense
│   ├── pbix_analyser.py        # PBIX analyser (classic + modern view)
│   ├── more_detailed_analysis.py
│   ├── modelling.py            # Relationship diagram
│   ├── project_view.py         # TMDL · PBIR · PBIP editor and Changes tab
│   ├── health_check.py         # Health check and one-click fixes
│   ├── dax_dependencies.py
│   ├── compare_files.py
│   ├── documentation.py
│   ├── workspaces.py           # Fabric sign-in, explorer, "Analyse this model"
│   ├── refresh_monitor.py
│   ├── lineage.py
│   ├── gateways.py
│   ├── dax_utility.py          # Utilities: DAX
│   └── sql_utility.py          # Utilities: SQL
├── src/
│   ├── report.py, visuals.py   # Reading PBIX report layouts
│   ├── model_info.py           # One model shape from PBIX, live TMSL/TMDL, or the demo
│   ├── model_source.py         # "Upload / Live / Demo" picker
│   ├── shared_files.py         # Keeps uploaded PBIX files across pages, and Clear all
│   ├── health.py, fixes.py     # Health rules and the fixes
│   ├── pbip.py                 # PBIX → TMDL / PBIR / PBIP, and file checks
│   ├── code_editor.py          # Foldable, editable code editor component
│   ├── model_diagram.*         # Modelling diagram
│   ├── graph.html, graph_view.py   # Graph used by DAX dependencies and Lineage
│   ├── dax.py, dax_tools.py    # DAX references, formatter and explainer
│   ├── sql_tools.py            # SQL formatter, converter and explainer (sqlglot)
│   ├── compare.py, docs.py     # Compare and documentation
│   ├── fabric_client.py        # Cached pyfabricops calls
│   ├── modern_view.py, ui.py   # Shared red/grey look
│   ├── migrator/               # Tableau migrator (+ Microsoft schemas and base theme)
│   └── qlik/                   # Qlik migrator
├── samples/                    # Tableau (git submodule) and Qlik examples
└── tests/
```

---

## Known limitations

- **Real files:** the newer pages are tested with the demo model and simulated Fabric responses. Check results on
  your own reports, especially the PBIX → PBIR conversion: some visual formatting from older PBIX files may not carry
  over exactly.
- **"Possibly unused"** columns and measures ignore page- and report-level filters, so check before deleting.
- **PBIP in Power BI Desktop:** turn on the PBIP and TMDL preview features to open downloaded projects.
- **The DAX formatter** follows SQLBI's layout rules but isn't the official daxformatter.com service.
- **Very large PBIX files** (hundreds of MB) can take a while to read.

---

## Dependencies

Main libraries (full list in `requirements.txt`):

| Library | Used for |
|---|---|
| [Streamlit](https://streamlit.io/) | The app |
| [PBIXRay](https://github.com/Hugoberry/pbixray) | Reading PBIX data models |
| [pyfabricops](https://github.com/alisonpezzott/pyfabricops) | Fabric and Power BI APIs |
| [sqlglot](https://github.com/tobymao/sqlglot) | Parsing, formatting and converting SQL |
| pandas, openpyxl | Tables and Excel export |
| jsonschema, referencing | Checking PBIR files against Microsoft's schemas |
| pyarrow, lz4 | Parquet conversion and PBIX decompression |

## Licence

For internal use at J&J. The bundled Microsoft Fabric JSON schemas in `src/migrator/resources/schemas/` are under
their own MIT licence.
