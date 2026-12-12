import streamlit as st

from src import docs, ui
from src.model_source import pick_model

ui.setup("Documentation", ":material/description:")
ui.hero("Documentation", "One-click model documentation to hand to other teams.", icon="doc")

mi = pick_model("doc")
if mi is None:
    st.stop()

ALL = ["Tables", "Columns", "Measures", "Relationships", "Security", "Report"]
c1, c2 = st.columns([3, 2])
with c1:
    sections = st.multiselect("Sections", ALL, default=ALL, key="doc_sections")
with c2:
    author = st.text_input("Prepared by (optional)", key="doc_author")

c = mi.counts()
ui.stats([("Tables", c["tables"], False), ("Columns", c["columns"], False), ("Measures", c["measures"], True),
          ("Relationships", c["relationships"], False), ("Pages", c["pages"] if c["pages"] is not None else "—", False)])

page = docs.build_html(mi, sections, author)
base = mi.name.replace(" ", "_")
d1, d2, d3, _ = st.columns([1, 1, 1, 2])
d1.download_button("HTML / PDF", page, f"{base}_documentation.html", "text/html", icon=":material/download:", type="primary",
                   width="stretch", help="Open it in a browser and print to PDF, or open it in Word.")
d2.download_button("Markdown", docs.build_markdown(mi, sections), f"{base}_documentation.md", "text/markdown",
                   icon=":material/download:", width="stretch")
d3.download_button("Excel", docs.build_excel(mi), f"{base}_documentation.xlsx", icon=":material/download:", width="stretch",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

st.markdown("#### Preview")
st.iframe(page, height=760)
