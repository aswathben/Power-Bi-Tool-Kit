"""Standalone exercises for Python and Spark notebooks."""
from src.skill_definition import FABRIC, Skill


def notebook(topic, title, goal, steps, result, code):
    runtime = "Python 3 with pandas" if topic == "Python" else "a PySpark notebook with a Spark session named spark"
    return Skill(FABRIC, title, goal, None, runtime, steps, result, topic, code)


NOTEBOOK_SKILLS = (
    notebook("Python", "Profile a sales extract", "Count missing values and duplicate order IDs with pandas.", (
        "Run the sample and distinguish missing amounts from repeated identifiers.",
        "Check the expected one missing amount and two rows sharing an order ID.",
        "Replace the sample with a test extract. Confirm its grain before treating a repeated ID as an error.",
    ), "A column profile and a count of rows with repeated keys.",
    '''import pandas as pd

sales = pd.DataFrame({"order_id": [1, 2, 2], "amount": [25, None, 40]})
profile = pd.DataFrame({"missing": sales.isna().sum(), "distinct": sales.nunique()})
repeated = sales["order_id"].duplicated(keep=False).sum()
assert profile.loc["amount", "missing"] == 1 and repeated == 2
print(profile)
print("Rows sharing an ID", repeated)'''),
    notebook("Python", "Reconcile report totals", "Compare a source extract with exported Power BI totals by region.", (
        "Use integer cents and align the reporting period, currency and filters first.",
        "Aggregate each input and keep unmatched regions on either side. Review missing rows separately from numerical differences.",
        "Confirm the sample finds a 50-cent East variance and a missing West report row.",
    ), "A variance table with match status and differences in cents.",
    '''import pandas as pd

source = pd.DataFrame({"region": ["East", "East", "West"], "cents": [500, 300, 200]})
report = pd.DataFrame({"region": ["East"], "cents": [750]})
def totals(frame):
    return frame.groupby("region", dropna=False)["cents"].sum(min_count=1)

audit = pd.concat({"source": totals(source), "report": totals(report)}, axis=1)
audit["difference"] = audit["source"] - audit["report"]
audit["missing_side"] = audit[["source", "report"]].isna().any(axis=1)
assert audit.loc["East", "difference"] == 50 and audit.loc["West", "missing_side"]
print(audit)'''),
    notebook("Python", "Validate a dimension join", "Catch missing lookup values before enriching a fact table.", (
        "Confirm product IDs are non-null and unique on the dimension side.",
        "Use a left merge with a many-to-one constraint. Keep the merge indicator to identify missing keys.",
        "Verify that product 99 is unmatched and that the join preserves the sales amount.",
    ), "An exception list with reconciled fact totals.",
    '''import pandas as pd

sales = pd.DataFrame({"product": [1, 1, 99], "amount": [10, 20, 5]})
products = pd.DataFrame({"product": [1, 2], "name": ["Pen", "Book"]})
assert products["product"].notna().all()
joined = sales.merge(products, on="product", how="left", validate="many_to_one", indicator=True)
missing = joined.loc[joined["_merge"] == "left_only", "product"]
assert missing.tolist() == [99] and joined["amount"].sum() == sales["amount"].sum()
print(joined)'''),
    notebook("Python", "Unpivot monthly budgets", "Convert wide month columns into a fact table with pandas.", (
        "Keep the department as a key and identify only the columns that represent months.",
        "Melt those columns and parse month labels as month-start dates.",
        "Confirm the four output rows preserve the original total of 100.",
    ), "A department-by-month budget table.",
    '''import pandas as pd

wide = pd.DataFrame({"department": ["A", "B"], "2025-01": [10, 20], "2025-02": [30, 40]})
months = ["2025-01", "2025-02"]
long = wide.melt(id_vars="department", value_vars=months, var_name="month", value_name="budget")
long["month"] = pd.to_datetime(long["month"], format="%Y-%m")
assert len(long) == 4 and long["budget"].sum() == wide[months].sum().sum() == 100
print(long)'''),
    notebook("Python", "Inventory report visuals", "Read PBIR visual metadata from a project ZIP with Python.", (
        "Run the in-memory ZIP example and inspect the page identifier and chart type.",
        "For your own project replace ZipFile(buffer) with ZipFile pointing to an authorised project archive.",
        "Compare counts with the PBIR tab. Review groups or unknown containers separately.",
    ), "A page and visual type inventory.",
    '''import json
from io import BytesIO
from zipfile import ZipFile

buffer = BytesIO()
with ZipFile(buffer, "w") as archive:
    archive.writestr("Demo.Report/definition/pages/p1/visuals/v1/visual.json",
                     json.dumps({"visual": {"visualType": "barChart"}}))

rows = []
with ZipFile(buffer) as archive:
    for path in archive.namelist():
        parts = path.split("/")
        if len(parts) >= 5 and parts[-5] == "pages" and parts[-3] == "visuals" and parts[-1] == "visual.json":
            doc = json.loads(archive.read(path))
            rows.append((parts[-4], doc.get("visual", {}).get("visualType", "group or unknown")))
assert rows == [("p1", "barChart")]
print(rows)'''),
    notebook("PySpark", "Keep the latest order event", "Deduplicate events with a deterministic Spark window.", (
        "Use a version number and a unique event ID as a tie-breaker for each order.",
        "Rank the newest events first and retain one row per order.",
        "Verify order 1 retains event 12 when both versions are equal. Check that order 2 remains present.",
    ), "One deterministic current record per order.",
    '''from pyspark.sql import Window, functions as F

events = spark.createDataFrame([(1, 2, 11), (1, 2, 12), (2, 1, 8)], ["order_id", "version", "event_id"])
window = Window.partitionBy("order_id").orderBy(F.desc("version"), F.desc("event_id"))
latest = events.withColumn("rn", F.row_number().over(window)).filter("rn = 1").drop("rn")
assert [r.event_id for r in latest.orderBy("order_id").collect()] == [12, 8]
latest.show()'''),
    notebook("PySpark", "Find orphan fact keys", "Use a Spark left anti join to identify missing dimension members.", (
        "Build a small fact table with an unknown product and a null key.",
        "Run a left anti join and separate missing IDs from non-null IDs absent from the lookup.",
        "Confirm one null and one unmatched ID. Use grouped counts for larger datasets.",
    ), "A list of fact rows requiring a product mapping.",
    '''from pyspark.sql import functions as F

facts = spark.createDataFrame([(1,), (99,), (None,)], "product int")
products = spark.createDataFrame([(1,), (2,)], "product int")
orphans = facts.join(products, "product", "left_anti")
assert orphans.filter(F.col("product").isNull()).count() == 1
assert orphans.filter("product = 99").count() == 1
orphans.show()'''),
    notebook("PySpark", "Aggregate lakehouse sales", "Prepare monthly region totals for a semantic model.", (
        "Run the synthetic transactions first. For a lakehouse exercise, adapt the input to a table with the same columns.",
        "Convert ISO dates to month starts, then aggregate by month and region.",
        "Confirm the two January transactions total 35. Check missing dates before using the output.",
    ), "Monthly sales with a transaction count for reconciliation.",
    '''from pyspark.sql import functions as F

sales = spark.createDataFrame([
    ("2025-01-01", "West", 10), ("2025-01-31", "West", 25), ("2025-02-01", "West", 5)
], ["day", "region", "amount"])
dated = sales.withColumn("month", F.trunc(F.to_date("day"), "month"))
assert dated.filter("month IS NULL").count() == 0
monthly = dated.groupBy("month", "region").agg(F.sum("amount").alias("total"), F.count("*").alias("rows"))
assert [r.total for r in monthly.orderBy("month").collect()] == [35, 5]
monthly.orderBy("month").show()'''),
    notebook("PySpark", "Inspect schema drift", "Detect added, removed and changed Spark columns before a load.", (
        "Define an expected schema independently of the incoming data.",
        "Compare top-level field names and SQL types. Review nullability separately.",
        "Check that amount changed type, region disappeared and channel was added.",
    ), "A schema difference report for a load decision.",
    '''expected = {"id": "int", "amount": "bigint", "region": "string"}
incoming = spark.createDataFrame([(1, "10", "Web")], "id int, amount string, channel string")
actual = dict(incoming.dtypes)
added = actual.keys() - expected.keys()
removed = expected.keys() - actual.keys()
changed = {k for k in expected.keys() & actual.keys() if expected[k] != actual[k]}
assert (added, removed, changed) == ({"channel"}, {"region"}, {"amount"})
print("Added", added, "Removed", removed, "Changed", changed)'''),
    notebook("PySpark", "Select an incremental batch", "Load a bounded window of change events using a watermark.", (
        "Use a monotonically increasing change sequence. Record the previous successful watermark and a fixed upper bound.",
        "Exclude the previous bound and include the current one. Compare two consecutive batches.",
        "Verify no gaps or duplicates. In a real pipeline advance the watermark only after the target write succeeds.",
    ), "Two disjoint batches with tested boundary values.",
    '''from pyspark.sql import functions as F

events = spark.createDataFrame([(10,), (11,), (12,), (13,)], ["sequence_id"])
def batch(low, high):
    seq = F.col("sequence_id")
    return events.filter((seq > low) & (seq <= high))

first, second = batch(10, 12), batch(12, 13)
assert first.count() == 2 and second.count() == 1
assert first.intersect(second).count() == 0
first.unionByName(second).orderBy("sequence_id").show()'''),
)
