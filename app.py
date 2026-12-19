from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Power BI toolkit", page_icon=":material/analytics:", layout="wide")

ASSETS = Path(__file__).parent / "assets"
st.logo(str(ASSETS / "logo.svg"), icon_image=str(ASSETS / "icon.svg"), size="large")

# Sidebar: compact, white, red for the current page, grey for everything else.
st.html("""
<style>
section[data-testid="stSidebar"] { background:#FFFFFF; border-right:1px solid #E7E9EC; }
section[data-testid="stSidebar"] [data-testid="stSidebarContent"] { padding:0 10px; }
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] { height:auto; min-height:0; padding:14px 6px 10px; margin:0 0 4px;
  border-bottom:1px solid #F0F1F3; align-items:center; }
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] img { height:36px !important; max-width:none; }
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] { padding:0 0 12px; }
[data-testid="stSidebarNav"] { padding-top:2px; }
[data-testid="stSidebarNavItems"] { padding:0; max-height:none; }
[data-testid="stNavSectionHeader"] { margin:12px 0 3px; padding:0 8px; }
[data-testid="stNavSectionHeader"] p, [data-testid="stNavSectionHeader"] span {
  font-size:10.5px !important; font-weight:700 !important; letter-spacing:.09em; text-transform:uppercase; color:#9A9EA5 !important; }
[data-testid="stNavSectionHeader"]:first-child { margin-top:4px; }
[data-testid="stSidebarNavLink"] { height:30px; min-height:30px; margin:1px 0; padding:0 10px; border-radius:8px; position:relative;
  transition:background .12s, color .12s; }
[data-testid="stSidebarNavLink"] span, [data-testid="stSidebarNavLink"] p { font-size:13.5px !important; color:#4A4E55 !important; font-weight:500; }
[data-testid="stSidebarNavLink"] [data-testid="stIconMaterial"] { color:#9A9EA5 !important; font-size:18px !important; }
[data-testid="stSidebarNavLink"]:hover { background:#F4F5F7; }
[data-testid="stSidebarNavLink"]:hover span { color:#1E2024 !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] { background:#FDECEC; }
[data-testid="stSidebarNavLink"][aria-current="page"]::before { content:""; position:absolute; left:0; top:7px; bottom:7px; width:3px;
  border-radius:0 3px 3px 0; background:#D71920; }
[data-testid="stSidebarNavLink"][aria-current="page"] span, [data-testid="stSidebarNavLink"][aria-current="page"] p { color:#A8121A !important; font-weight:700 !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] [data-testid="stIconMaterial"] { color:#D71920 !important; }
[data-testid="stSidebarNavSeparator"] { display:none; }
</style>
""")

page = st.navigation({
    "Accelerator": [
        st.Page("app_pages/tableau_migrator.py", title="Tableau to Power BI", icon=":material/rocket_launch:"),
        st.Page("app_pages/qlik_migrator.py", title="Qlik Sense to Power BI", icon=":material/move_up:"),
    ],
    "PBIX analyser": [
        st.Page("app_pages/pbix_analyser.py", title="PBIX analyser", icon=":material/analytics:"),
        st.Page("app_pages/more_detailed_analysis.py", title="More detailed analysis", icon=":material/query_stats:"),
        st.Page("app_pages/modelling.py", title="Modelling", icon=":material/schema:"),
        st.Page("app_pages/report_lineage.py", title="Report lineage", icon=":material/device_hub:"),
        st.Page("app_pages/project_view.py", title="TMDL · PBIR · PBIP", icon=":material/folder_code:"),
        st.Page("app_pages/health_check.py", title="Health check", icon=":material/health_and_safety:"),
        st.Page("app_pages/dax_dependencies.py", title="DAX dependencies", icon=":material/account_tree:"),
        st.Page("app_pages/compare_files.py", title="Compare files", icon=":material/compare_arrows:"),
        st.Page("app_pages/documentation.py", title="Documentation", icon=":material/description:"),
        st.Page("app_pages/dev_toolbox.py", title="Developer toolbox", icon=":material/construction:"),
    ],
    "Fabric & Power BI": [
        st.Page("app_pages/workspaces.py", title="Workspaces", icon=":material/cloud:"),
        st.Page("app_pages/refresh_monitor.py", title="Refresh monitor", icon=":material/sync:"),
        st.Page("app_pages/lineage.py", title="Lineage", icon=":material/lan:"),
        st.Page("app_pages/gateways.py", title="Gateways & connections", icon=":material/router:"),
    ],
    "Learn": [
        st.Page("app_pages/skills.py", title="Skills catalogue", icon=":material/school:"),
    ],
    "Utilities": [
        st.Page("app_pages/dax_utility.py", title="DAX", icon=":material/function:"),
        st.Page("app_pages/sql_utility.py", title="SQL", icon=":material/database:"),
    ],
}, position="sidebar")
page.run()
