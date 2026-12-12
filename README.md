# PBIX Analyser for J&J

A comprehensive Power BI (.pbix) file analysis tool built with Streamlit. Extract, analyze, and visualize detailed metadata from Power BI reports including data models, visuals, relationships, and report structure.

## 🌟 Features

### 📊 Comprehensive Analysis
- **Report Summary**: High-level metrics including pages, visuals, slicers, tables, measures, and security settings
- **Page Analysis**: Detailed breakdown of each report page with visual counts and filters
- **Visual Analysis**: Complete inventory of all visuals with their properties, fields, and configurations
- **Data Model Analysis**: Tables, relationships, columns, and statistics
- **DAX Analysis**: Measures, calculated columns, and DAX tables
- **Security Analysis**: Row-level security (RLS) rules
- **M Parameters**: Power Query parameters including incremental refresh detection

### 🔍 Advanced Filtering
- **Global Text Search**: Search across all tables simultaneously
- **Column Filters**: Multi-select filters for each column in every table
- **Smart Highlighting**: Automatically highlights suspicious elements for review
- **Filter Persistence**: Filters maintain state across different views

### 📦 Batch Processing
- **Multi-File Analysis**: Process multiple PBIX files at once
- **Aggregated Results**: Combined analysis across all files
- **Report Comparison**: Easy comparison with "Report Name" column in all tables
- **Progress Tracking**: Visual progress bar for batch operations

### 📥 Export Options
- **Excel Export**: Download all analysis results as a multi-sheet Excel workbook
- **Filtered Data**: Export includes current filter state

## 🚀 Getting Started

### Prerequisites
- Python 3.9 or higher
- Virtual environment (recommended)

### Installation

1. **Clone or download this repository**

2. **Create and activate virtual environment**
   ```bash
   cd pbi-extractor-pbixray
   python3 -m venv evn_name
   source evn_name/bin/activate  # On macOS/Linux
   # OR
   evn_name\Scripts\activate  # On Windows
   ```

3. **Install dependencies**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

### Running the Application

```bash
streamlit run app.py
```

The application will open in your default web browser at `http://localhost:8501`

## 📖 Usage Guide

### Single File Analysis

1. Select "Single File Analysis" mode
2. Upload a PBIX file using the file uploader
3. Wait for analysis to complete
4. Explore different sections:
   - Report Summary (overall metrics)
   - Table Analysis (Power Query tables)
   - Relationships Analysis
   - Column Analysis
   - DAX Measures & Calculated Columns
   - Page Summary
   - Visual Summary
   - Row-Level Security
5. Use the global search to filter across all tables
6. Download the complete analysis as Excel

### Multi-File Analysis

1. Select "Multi-File Analysis" mode
2. Upload multiple PBIX files
3. Click "Start Batch Processing"
4. Wait for all files to be processed
5. View aggregated results with "Report Name" column for easy filtering
6. Use global search to find specific items across all reports
7. Download aggregated analysis as Excel

## 🚀 Accelerator: Tableau to Power BI

Upload `.twb` or `.twbx` files and download a PBIP project (TMDL model and PBIR report).

| Layer | What it does |
|---|---|
| 1. Assess | Lists every item as Automated, Review or Manual, with the reason |
| 2. Convert | Writes Power Query, TMDL, DAX and PBIR. Formulas can be corrected in the app |
| 3. Validate | Checks the files against Microsoft's schemas and looks for broken references |

Formulas without a known DAX equivalent become blank placeholders with the original formula in the
description. They are never guessed. The checks cannot open Power BI Desktop, so always open the project
there, refresh it and compare totals with Tableau.

**Not migrated:** colours, fonts and tooltips, data blending, stories, sets, most table calculations,
data source filters, value aliases, images, extensions, and data held only in a Tableau extract.

## 🚀 Accelerator: Qlik Sense to Power BI

Uses the same three layers and the same PBIP output as the Tableau page.

**What to upload**
- **Best:** a zip of a `qlik app unbuild` folder (qlik-cli) or a `corectl unbuild` folder. This migrates the
  load script, master items, variables, sheets and charts. If you add the CSV or Excel files to the zip,
  column names, types and unique keys are read from them.
- **Load script only:** a `.qvs` file. This migrates the data model only.
- **`.qvf` file:** only the load script can be read from it.

**What is converted**
- **Load script:** becomes Power Query. This covers CSV/Excel files, SQL (SQL Server, PostgreSQL,
  MySQL, Oracle, Snowflake, otherwise ODBC), INLINE data, preceding loads, RESIDENT, WHERE, GROUP BY,
  LEFT/INNER JOIN, CONCATENATE, MAPPING LOAD with ApplyMap, DROP, RENAME and `$(variables)`.
- **Master calendars:** made with AUTOGENERATE, they become a DAX `CALENDAR()` table.
- **Associations:** tables linked by shared field names become relationships.
- **Not linked automatically:** synthetic keys and loops are reported but not created.
- **Expressions:** become DAX. This covers set analysis (`{<Field={...}>}`, `{1}`, `-=`, `*=`,
  searches, `$(=...)`), `TOTAL`, `Aggr()` inside an aggregation, and the common scalar, text and date functions.
- **Charts:** bar, line, combo, pie, table, pivot table, KPI, gauge, scatter, treemap and filter panes
  become Power BI visuals in the same layout.

**QVD files:** if you add them to the zip or upload them in the "Data files" box, they are read offline.
Their columns, types and keys are used, and the data is converted to Parquet, which Power BI can load. The Parquet
files are in the `Converted data` folder of the download; copy them into the data folder before refreshing.
Without the QVD, the table is created empty and marked Manual.

**Section access:** this becomes row-level security. The access table is loaded as a hidden table.
- **Per-user role:** a role called "Section access" gives each person (matched by sign-in email, `USERPRINCIPALNAME()`)
  the values listed for them; `*` means all values.
- **Group roles:** rows with a GROUP get one role per group, for the matching Azure AD group.
- **Check after migration:**
  - Change DOMAIN\\name IDs to emails.
  - Check where Power BI and Qlik differ. With several reduction fields, Power BI filters each field on its own. `*`
    gives every value in the data, while Qlik gives only the values listed in the access table.
  - Test with View as role.
- **Not migrated:** OMIT (hiding fields).

**Not migrated:** chart functions such as Above(), RowNo() and Rank(), alternate states, bookmarks, stories, maps,
containers, extensions and colours.

Samples are in `samples/qlik/`. The Sales Analysis sample includes its data, so you can refresh it in Power BI.

## ✅ Running the tests

From the project folder, with the virtual environment active:

```bash
python -m unittest discover -s tests -t .
```

The tests need no PBIX files, network or sign-in. They cover every page (with the built-in demo model), the health
check and its fixes, the TMDL / PBIR / PBIP conversion, compare, documentation, the DAX and SQL utilities, and the
Fabric pages against a fake tenant (`tests/test_new_pages.py` swaps pyfabricops for canned responses).

## 📁 Project Structure

```
pbxa-main/
├── app.py                          # Left menu
├── app_pages/
│   ├── tableau_migrator.py         # Accelerator: Tableau
│   ├── qlik_migrator.py            # Accelerator: Qlik Sense
│   ├── pbix_analyser.py            # PBIX analyser (previously app.py)
│   └── more_detailed_analysis.py   # Previously in pages/
├── src/
│   ├── report.py, visuals.py, ...  # PBIX analysis
│   └── migrator/
│       ├── parser.py               # Reads Tableau workbooks
│       ├── dax.py                  # Tableau formulas to DAX
│       ├── convert.py              # Decides how each item migrates
│       ├── tmdl.py, pbir.py        # Write the model and report
│       ├── package.py              # PBIP project, zip and Excel report
│       ├── validate.py             # Layer 3 checks
│       ├── ui.py                   # Shared results view for both migrators
│       └── resources/              # Microsoft schemas (MIT licence) and base theme
│   └── qlik/
│       ├── reader.py               # Reads unbuild zips, .qvs and .qvf
│       ├── qvd.py                  # Reads QVD files and converts them to Parquet
│       ├── script.py               # Load script to Power Query
│       ├── expr.py                 # Qlik expressions and set analysis to DAX
│       ├── convert.py              # Tables, relationships, master items, sheets
│       └── pipeline.py             # Runs the three layers
├── samples/tableau/                # Example workbooks
├── samples/qlik/                   # Example Qlik apps
└── tests/
```

## 🔧 Features by Section

### Report Summary
- Total pages, visuals, slicers (direct/indirect)
- Static elements count
- Filter counts (page + visual level)
- Tables, measures, columns
- Incremental refresh detection
- Row-level security detection

### Visual Summary
- Visual type and title
- Page location
- Field display and query names
- Field types and formats
- Measure detection
- Aggregation functions
- Projection types
- Active state
- **Suspect flag** (highlights visuals that may need review)
- Hidden visual detection

### Table Analysis
- Table names and sources
- Power Query expressions
- Partition information
- Refresh policies

### Relationships Analysis
- From/To tables and columns
- Cardinality (1-to-many, many-to-one, etc.)
- Cross-filter direction
- Active/Inactive state

### Security Analysis
- RLS roles and rules
- Table filters
- DAX filter expressions

## 📦 Dependencies

Core dependencies:
- `streamlit>=1.50.0` - Web application framework
- `pandas>=2.0.0` - Data manipulation
- `openpyxl>=3.1.5` - Excel export
- `lz4>=4.4.4` - Compression support
- `pbixray>=0.1.0` - PBIX extraction library
- `streamlit-aggrid>=0.3.0` - Enhanced data tables

## 🐛 Troubleshooting

### Virtual Environment Issues
If you get "bad interpreter" errors:
```bash
# Remove broken virtual environment
rm -rf evn_name

# Create new one
python3 -m venv evn_name
source evn_name/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### PBIX File Not Loading
- Ensure the file is a valid .pbix file
- Check file permissions
- Try re-uploading the file
- Check file size (very large files may take longer)

### Search Not Working
- Clear the search box and try again
- Check for typos in search terms
- Try simpler search terms

## 🔐 Security & Privacy

- All processing is done locally on your machine
- No data is sent to external servers
- PBIX files are processed in-memory
- Session data is cleared when you close the browser

## 📝 Notes

- **Incremental Refresh Detection**: Automatically detects presence of RangeStart parameter
- **Hidden Visuals**: Detects and flags hidden visuals (e.g., for cross-filtering)
- **Slicer Categorization**: Separates direct (visible) and indirect (hidden) slicers
- **Suspect Flagging**: Automatically flags visuals containing specific keywords for review

## 🚧 Known Limitations

1. Very large PBIX files (>500MB) may take significant time to process
2. Some custom visuals may not have complete metadata extraction

## 🛠️ Development

### Adding New Features
1. Create new functions in appropriate modules under `src/`
2. Follow the existing code structure and naming conventions
3. Keep functions focused and reusable
4. Test thoroughly with various PBIX files

### Code Style
- Use clear, descriptive function names
- Add docstrings to all functions
- Follow Python PEP 8 guidelines
- Keep functions focused on single responsibility

## 📄 License

This project is for internal use at J&J.

## 👥 Support

For questions, issues, or feature requests:
1. Check the documentation files
2. Review the troubleshooting section
3. Contact the development team

## 🙏 Acknowledgments

Built with:
- [Streamlit](https://streamlit.io/) - Application framework
- [PBIXRay](https://github.com/data-goblins/pbixray) - PBIX extraction
- [Pandas](https://pandas.pydata.org/) - Data manipulation
- [OpenPyXL](https://openpyxl.readthedocs.io/) - Excel export

---

**Last Updated**: October 2025
