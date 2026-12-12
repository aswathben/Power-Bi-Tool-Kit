import io
import zipfile
from pathlib import Path
import streamlit as st
from src.migrator.dax import Unsupported
from src.migrator.ui import show_results
from src.qlik.pipeline import migrate_qlik
from src.qlik.reader import QlikError

SAMPLES = Path(__file__).parent.parent / "samples" / "qlik"
EDITABLE = ("Master measure", "Chart measure", "Master dimension", "Calculated dimension")


@st.cache_data(max_entries=30, show_spinner="Running the three layers...")
def run(data, filename, overrides, data_folder, extra_files):
    return migrate_qlik(data, filename, dict(overrides), data_folder, extra_files)


@st.cache_data(max_entries=10)
def zip_folder(folder):
    """Samples are stored as unbuild folders; zip one the way a user would upload it."""
    buffer = io.BytesIO()
    root = Path(folder)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.name.startswith("."):
                archive.write(path, f"{root.name}/{path.relative_to(root).as_posix()}")
    return buffer.getvalue()


def sample_list():
    if not SAMPLES.exists():
        return {}
    out = {p.parent.name: p.parent for p in sorted(SAMPLES.rglob("script.qvs"))}
    out.update({p.stem: p for p in sorted(SAMPLES.rglob("*.qvs")) if p.name != "script.qvs"})
    return out


st.title("Qlik Sense to Power BI migrator")
st.caption("Assess, convert and validate Qlik Sense apps. Apps are processed inside this app and are not sent to any outside service.")

overrides = st.session_state.setdefault("qlik_overrides", {})
samples = sample_list()

left, right = st.columns(2)
uploads = left.file_uploader("Qlik Sense apps", type=["zip", "qvs", "qvf", "txt"], accept_multiple_files=True,
                             help="A zipped `qlik app unbuild` folder gives the best result. A .qvs load script or a .qvf file "
                                  "migrates the data model only.")
sample = right.selectbox("Or try a sample app", samples, index=None, placeholder="Choose a sample", disabled=bool(uploads))
data_folder = right.text_input(
    "Folder with the CSV or Excel files (optional)", placeholder=r"C:\Data\Sales",
    help="Replaces the lib:// folder paths. You can also change it later in Power BI under Edit parameters.")
data_uploads = right.file_uploader(
    "Data files the script loads (optional)", type=["qvd", "csv", "txt", "xlsx"], accept_multiple_files=True,
    help="QVD files are converted to Parquet, which Power BI can read. CSV and Excel files give column names, "
         "types and keys. Files are matched to the script by file name.")
extra_files = tuple((f.name, f.getvalue()) for f in data_uploads or [])

with left.expander("How to export a Qlik Sense app", icon=":material/help:"):
    st.markdown("""
- **Whole app (recommended):** run `qlik app unbuild --app <app id> --dir MyApp` with qlik-cli,
  then zip the `MyApp` folder and upload the zip. Older setups can use `corectl unbuild` instead.
- **Add data files (optional):** put the QVD, CSV or Excel files in the zip, or upload them in the box on the right.
  QVD files are converted to Parquet so Power BI can load them. CSV and Excel files give column names and types,
  and show which columns are unique so relationships get the right direction.
- **Load script only:** in the Data load editor, copy the script into a text file saved as `.qvs`.
- **.qvf file:** only the load script can be read from it, so sheets are not migrated.
""")

sources = {}
for upload in uploads or []:
    base, ext = upload.name.rsplit(".", 1) if "." in upload.name else (upload.name, "")
    name, n = base, 2
    while name in sources:
        name, n = f"{base} ({n})", n + 1
    sources[name] = (upload.getvalue(), f"{name}.{ext}")
if not sources and sample:
    path = samples[sample]
    sources[sample] = (zip_folder(str(path)), f"{sample}.zip") if path.is_dir() else (path.read_bytes(), path.name)

if not sources:
    with st.container(border=True):
        st.markdown("""
**How it works**

1. **Assess:** lists every table, master item, variable, sheet and chart as automated, review or manual.
2. **Convert:** turns the load script into Power Query, expressions and set analysis into DAX, and sheets into
   report pages, all in a PBIP project with a TMDL model and a PBIR report. You can correct any formula.
3. **Validate:** checks the project against Microsoft's file formats and looks for broken references.
""")
    st.stop()

results = {}
for name, (data, filename) in sources.items():
    try:
        results[name] = run(data, filename, tuple(sorted(overrides.get(name, {}).items())), data_folder, extra_files)
    except (QlikError, Unsupported) as exc:
        st.error(f"**{name}** could not be read. {exc}", icon=":material/error:")
if not results:
    st.stop()

converted = sorted({p for m in results.values() for p in m.plan.extra_files})
if converted:
    st.info(f"{len(converted)} QVD file(s) were converted to Parquet: {', '.join(converted)}. They are in the "
            "**Converted data** folder of the download. Copy them into the data folder before you refresh in Power BI.",
            icon=":material/swap_horiz:")

show_results(results, overrides, EDITABLE, "Qlik", "qlik")
