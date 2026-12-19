import streamlit as st

from src import ui
from src.skill_catalogue import FABRIC, POWER, SKILLS, search_skills, skill_archive, topics

ui.setup("Skills catalogue", ":material/school:")
ui.hero("Skills catalogue", "Choose a guide to open a toolkit page or download a practice notebook.",
        badge=f"{len(SKILLS)} skills")
search, platform, category = st.columns([3, 2, 2])
query = search.text_input("Search skills", placeholder="Try PBIR, DAX or PySpark", icon=":material/search:")
area = platform.radio("Platform", ["All", POWER, FABRIC], horizontal=True)
topic = category.selectbox("Topic", ["All", *topics(area)])
matches = search_skills(area, query, topic)
if not matches:
    st.info("No matching skills. Try a shorter search or set both filters to All.")
    st.stop()

summary, download = st.columns([2, 1], vertical_alignment="center")
notebooks = sum(s.page is None for s in matches)
counts = f"Showing {len(matches)} of {len(SKILLS)} skills"
if notebooks:
    counts += f" · {notebooks} practice notebook" + ("s" if notebooks > 1 else "")
summary.caption(counts)
download.download_button("Download matching skills", skill_archive(matches), "toolkit-skills.zip",
                         "application/zip", icon=":material/download:", width="stretch")
for start in range(0, len(matches), 2):
    for col, skill in zip(st.columns(2), matches[start:start + 2]):
        with col.container(border=True):
            st.badge(skill.topic or skill.area, color="orange" if skill.area == POWER else "green")
            st.markdown(f"#### {skill.title}")
            st.write(skill.goal)
            with st.expander("Step-by-step guide"):
                for i, step in enumerate(skill.steps, 1):
                    st.markdown(f"{i}. {step}")
                if skill.example:
                    st.caption(skill.guidance)
                    st.code(skill.example, language="python" if skill.page is None else None, wrap_lines=True)
                st.markdown(f"**Deliverable** — {skill.result}")
                st.download_button("Download skill (.zip)", skill_archive([skill]), f"{skill.slug}.zip",
                                   "application/zip", key=f"download_{skill.slug}")
            if skill.page is None:
                st.download_button("Download notebook (.ipynb)", skill.notebook(), f"{skill.slug}.ipynb",
                                   "application/x-ipynb+json", key=f"notebook_{skill.slug}", icon=":material/download:")
            else:
                ui.page_link(f"app_pages/{skill.page}.py", f"Open {skill.tool}", ":material/arrow_forward:")
