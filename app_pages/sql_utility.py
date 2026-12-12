import pandas as pd
import streamlit as st
from sqlglot.errors import ParseError

from src import ui
from src.sql_tools import DIALECTS, explain_sql, format_sql

ui.setup("SQL", ":material/database:")
ui.hero("SQL", "Format SQL, convert it between dialects, and understand what a query does. Runs inside this app.", icon="gateway")

SAMPLES = {
    "Sales by region (CTE, join, window)": """with recent as (select * from sales.orders where order_date >= dateadd(day,-30,getdate()))
select top 10 c.region, count(distinct o.order_id) as orders, sum(o.amount) total, rank() over(order by sum(o.amount) desc) rnk
from recent o left join dbo.customers c on o.customer_id=c.id
where c.status='active' and year(o.order_date)=2026 group by c.region having sum(o.amount)>1000 order by total desc""",
    "Customers with no orders": "select c.id, c.name from dbo.customers c where c.id not in (select customer_id from sales.orders) and c.name like '%Ltd'",
    "Update and delete": "update dbo.products set price = price * 1.05 where category = 'Bikes'; delete from staging.load_log",
    "Union of two sources": "select id, name, 'EU' as region from eu.customers union select id, name, 'US' from us.customers",
}


def load_sample():
    if st.session_state.sql_sample:
        st.session_state.sql_in = SAMPLES[st.session_state.sql_sample]


ss = st.session_state
ss.setdefault("sql_in", SAMPLES["Sales by region (CTE, join, window)"])
c1, c2, c3 = st.columns([2, 1.3, 1.3], vertical_alignment="bottom")
with c1:
    st.markdown("**Your SQL**")
with c2:
    read = st.selectbox("Written in", list(DIALECTS), format_func=DIALECTS.get, key="sql_read")
with c3:
    st.selectbox("Try a sample", [""] + list(SAMPLES), key="sql_sample", on_change=load_sample,
                 format_func=lambda s: s or "Pick a sample…")
src = st.text_area("Your SQL", key="sql_in", height=200, label_visibility="collapsed",
                   placeholder="Paste one or more SQL statements")


def show_parse_error(e: Exception):
    msg = str(e).split("\n")[0]
    st.error(f"This SQL couldn't be read as {DIALECTS[read]}. {msg}", icon=":material/error:")
    st.caption("Check the **Written in** dialect, or look near the position mentioned above.")


t_fmt, t_exp = st.tabs([":material/format_align_left: Formatter & converter", ":material/lightbulb: Understand"])

with t_fmt:
    o1, o2, o3, o4 = st.columns(4)
    write = o1.selectbox("Output dialect", list(DIALECTS), index=list(DIALECTS).index(read), format_func=DIALECTS.get, key="sql_write",
                         help="Pick a different dialect to convert the SQL, for example T-SQL to Snowflake.")
    indent = o2.selectbox("Indent", [4, 2], key="sql_ind", format_func=lambda n: f"{n} spaces")
    leading = o3.toggle("Commas at line start", key="sql_lead")
    lower = o4.toggle("Lower-case functions", key="sql_lower")
    if src.strip():
        try:
            out = format_sql(src, read=read, write=write, indent=indent, leading_comma=leading, lower_functions=lower)
            if write != read:
                st.info(f"Converted from {DIALECTS[read]} to {DIALECTS[write]}. Check anything dialect-specific before running it.",
                        icon=":material/swap_horiz:")
            st.code(out, language="sql", line_numbers=True)
            st.download_button("Download .sql", out, "formatted.sql", "text/plain", icon=":material/download:")
        except ParseError as e:
            show_parse_error(e)
        except Exception as e:
            st.error(f"Couldn't format this SQL: {e}", icon=":material/error:")
    else:
        st.caption("Paste some SQL above.")

with t_exp:
    if not src.strip():
        st.caption("Paste some SQL above.")
    else:
        try:
            stmts = explain_sql(src, read)
        except ParseError as e:
            show_parse_error(e)
            stmts = []
        except Exception as e:
            st.error(f"Couldn't read this SQL: {e}", icon=":material/error:")
            stmts = []
        for i, e in enumerate(stmts, 1):
            if len(stmts) > 1:
                st.markdown(f"### Statement {i} · {e['type']}")
            ui.card("In plain English", f'<div style="font-size:15px;line-height:1.6">{ui.md_inline(e["summary"])}</div>')
            ui.stats([(k, v, False) for k, v in e["metrics"].items()])
            left, right = st.columns([3, 2], gap="large")
            with left:
                st.markdown("#### Step by step")
                st.caption("In the order the database runs it, which isn't the order it's written.")
                for n, (label, text) in enumerate(e["steps"], 1):
                    st.markdown(f'<div style="display:flex;gap:12px;align-items:baseline;margin:8px 0;font-size:14px;line-height:1.55">'
                                f'<span class="ux-tag {"red" if label in ("Write", "Filter", "Filter groups") else "grey"}" style="flex:none;min-width:100px;text-align:center">{n}. {ui.esc(label)}</span>'
                                f'<span>{ui.md_inline(text)}</span></div>', unsafe_allow_html=True)
                if e["ctes"]:
                    st.markdown("#### Named intermediate results (CTEs)")
                    for c in e["ctes"]:
                        with st.expander(c["Name"], icon=":material/table_view:"):
                            st.code(format_sql(c["Definition"], read=read), language="sql")
            with right:
                st.markdown("#### Things to check")
                if e["warnings"]:
                    for w in e["warnings"]:
                        st.warning(w, icon=":material/warning:")
                else:
                    st.success("Nothing to flag.", icon=":material/check_circle:")
                st.markdown("#### Tables and columns")
                if e["columns"]:
                    rows = [{"Table": t, "Columns": ", ".join(cs)} for t, cs in e["columns"].items()]
                    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                                 column_config={"Columns": st.column_config.TextColumn(width="large")})
                else:
                    st.caption("No columns referenced.")
            if len(stmts) > 1:
                st.divider()
