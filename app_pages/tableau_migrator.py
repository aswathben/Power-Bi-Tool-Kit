from pathlib import Path
import streamlit as st
from src.migrator.parser import WorkbookError
from src.migrator.pipeline import migrate
from src.migrator.ui import show_results

SAMPLES = Path(__file__).parent.parent / "samples" / "tableau"
EDITABLE = ("Calculation", "Bin", "Group")


@st.cache_data(max_entries=30, show_spinner="Running the three layers...")
def run(data, filename, overrides, data_folder):
    return migrate(data, filename, dict(overrides), data_folder)


st.title("Tableau to Power BI migrator")
st.caption("Assess, convert and validate Tableau workbooks. Workbooks are processed inside this app and are not sent to any outside service.")

overrides = st.session_state.setdefault("migrator_overrides", {})
sample_files = {p.stem: p for p in sorted(SAMPLES.rglob("*.twb"))} if SAMPLES.exists() else {}

left, right = st.columns(2)
uploads = left.file_uploader("Tableau workbooks", type=["twb", "twbx"], accept_multiple_files=True)
sample = right.selectbox("Or try a sample workbook", sample_files, index=None, placeholder="Choose a sample",
                         disabled=bool(uploads))
data_folder = right.text_input(
    "Folder with the CSV or Excel files (optional)", placeholder=r"C:\Data\Sales",
    help="Used as the source path in Power BI. You can also change it later in Power BI under Edit parameters.")

sources = {}
for upload in uploads or []:
    name, n = upload.name.rsplit(".", 1)[0], 2
    while name in sources:
        name, n = f"{upload.name.rsplit('.', 1)[0]} ({n})", n + 1
    sources[name] = (upload.getvalue(), f"{name}.{upload.name.rsplit('.', 1)[1]}")
if not sources and sample:
    sources[sample] = (sample_files[sample].read_bytes(), sample_files[sample].name)

if not sources:
    with st.container(border=True):
        st.markdown("""
**How it works**

1. **Assess:** lists every item in the workbook as automated, review or manual.
2. **Convert:** builds a PBIP project with a TMDL model and a PBIR report. You can correct any formula.
3. **Validate:** checks the project against Microsoft's file formats and looks for broken references.
""")
    st.stop()

results = {}
for name, (data, filename) in sources.items():
    try:
        results[name] = run(data, filename, tuple(sorted(overrides.get(name, {}).items())), data_folder)
    except WorkbookError as exc:
        st.error(f"**{name}** could not be read. {exc}", icon=":material/error:")
if not results:
    st.stop()

show_results(results, overrides, EDITABLE, "Tableau", "migrator")
