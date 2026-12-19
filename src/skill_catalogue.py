"""User-facing workflows shared by the catalogue and downloadable skill files."""
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from src.skill_definition import FABRIC, POWER, Skill
from src.project_skills import PROJECT_SKILLS
from src.notebook_skills import NOTEBOOK_SKILLS

SKILLS = (
    Skill(POWER, "Audit model health", "Prioritise model issues before publishing.",
          "health_check", "Health check", (
              "Select the demo model or upload a PBIX file.",
              "Review critical findings first. Check the notes for skipped rules.",
              "Open View Details and inspect the affected objects before choosing a fix.",
          ), "An Excel health report with the highest-priority fixes highlighted in your review."),
    Skill(FABRIC, "Investigate refresh failures", "Find failed or stale semantic models in a workspace.",
          "refresh_monitor", "Refresh monitor", (
              "Connect to an authorised workspace and check the latest refresh status.",
              "Separate failed refreshes from successful refreshes that are overdue.",
              "Record the last refresh time and available error details. Redact sensitive values.",
          ), "A list of affected models, symptoms and next checks."),
    Skill(POWER, "Trace DAX dependencies", "Identify measures affected by a formula change.",
          "dax_dependencies", "DAX dependencies", (
              "Select a model and locate the measure you plan to edit.",
              "Trace the measures it references and the measures that depend on it.",
              "Choose a filter context and record the current results for comparison after editing.",
          ), "A dependency list and a regression test for the proposed change.", "DAX"),
    Skill(FABRIC, "Trace report lineage", "Follow a report back to its data sources and gateways.",
          "lineage", "Lineage", (
              "Select a workspace and locate the report.",
              "Follow its semantic model to any visible dataflows, lakehouses and connections.",
              "Mark missing links as unknown and record any shared upstream sources.",
          ), "A source-to-report dependency map with visibility gaps marked."),
    Skill(POWER, "Review relationships", "Check key columns, cardinality and filter direction.",
          "modelling", "Modelling", (
              "Choose a model and identify the fact and dimension tables.",
              "Inspect active relationships, especially many-to-many and two-way filters.",
              "For each unusual link, document the intended grain and a total to validate.",
          ), "A relationship review with specific validation cases.", "Data modelling"),
    Skill(FABRIC, "Inventory a workspace", "Document visible reports, semantic models and workspace access.",
          "workspaces", "Workspaces", (
              "Choose the workspace and record the review date.",
              "Group visible items by type and match reports to their semantic models.",
              "Review visible access entries and flag any permissions that need owner confirmation.",
          ), "A workspace inventory with access questions for the owner."),
    Skill(POWER, "Compare report versions", "Review differences between development and production PBIX files.",
          "compare_files", "Compare files", (
              "Select the production file as the baseline and the candidate as the second file.",
              "Review additions, changes and removals across the comparison tabs.",
              "Flag removed objects and changed calculations for regression testing.",
          ), "Release notes listing changes and validation priorities."),
    Skill(FABRIC, "Review gateway connections", "Inventory gateways and connections before a migration.",
          "gateways", "Gateways & connections", (
              "Review the gateways visible to your account.",
              "Inspect the connections and group them by source type.",
              "Record which mappings need confirmation. Omit credentials and connection secrets.",
          ), "A migration checklist of connections to verify."),
    Skill(POWER, "Design a star schema", "Separate facts and dimensions around a clear business grain.",
          "modelling", "Modelling", (
              "Write down what one fact row represents, such as one order line. Identify numeric values that can be summed.",
              "Group descriptive attributes into dimensions. Verify each dimension key is unique and every fact key has a match in the source data.",
              "Trace single-direction paths from dimensions to the fact. Compare sales totals before and after grouping by product.",
          ), "A proposed star schema and reconciliation totals.", "Data modelling",
          "Product[ProductKey]  1 → *  Sales[ProductKey]\nDate[DateKey]        1 → *  Sales[OrderDateKey]"),
    Skill(POWER, "Find duplicate dimension keys", "Check whether a proposed lookup key can support a one-to-many relationship.",
          "modelling", "Modelling", (
              "Identify the proposed one side in the diagram. Open its query in Power Query and adapt the sample to the previous step.",
              "Review nulls and duplicates. Also check blank text and case differences for text keys.",
              "Determine whether duplicates represent history, data errors or a finer grain. Resolve the cause and recheck unmatched fact keys.",
          ), "A key exception table and a decision on the correct grain.", "Data modelling",
          '''let
    Counts = Table.Group(Source, {"ProductKey"}, {{"Rows", each Table.RowCount(_), Int64.Type}}),
    Issues = Table.SelectRows(Counts, each [ProductKey] = null or [Rows] > 1)
in
    Issues'''),
    Skill(POWER, "Model multiple date roles", "Analyse sales by order date and ship date.",
          "modelling", "Modelling", (
              "Check that the calendar has one row per date and covers both date columns.",
              "For a shared slicer, review an active order-date link and an inactive ship-date link. Use separate date dimensions for independent slicers.",
              "Test the example in Power BI Desktop with an order placed in January and shipped in February. Verify February includes it by ship date.",
          ), "A date relationship plan and a validated shipping measure.", "Data modelling",
          """Shipped Sales = CALCULATE([Sales Amount], USERELATIONSHIP('Date'[Date], Sales[ShipDate]))"""),
    Skill(POWER, "Calculate a weighted margin", "Correct DAX totals by dividing aggregated amounts.",
          "dax_utility", "DAX", (
              "Confirm that Profit and Revenue are additive amounts. Inspect the measure in the formatter.",
              "Test two rows with profits of 10 and 20 and revenues of 100 and 400 in Power BI Desktop.",
              "Expect 10% and 5% by row, 6% overall and BLANK for zero or blank total revenue. Check a product filter too.",
          ), "A margin measure with detail and total test cases.", "DAX",
          "Margin % = DIVIDE(SUM(Sales[Profit]), SUM(Sales[Revenue]))"),
    Skill(POWER, "Calculate share of selected sales", "Use DAX filter context to compare a category with the visible selection.",
          "dax_utility", "DAX", (
              "Use Product[Category] on matrix rows and confirm [Sales Amount] responds to the category slicer.",
              "Inspect how ALLSELECTED changes the denominator. Test in Power BI Desktop with two selected categories worth 30 and 70.",
              "Check for 30%, 70% and a 100% total. Select one nonzero category and expect 100%. A zero denominator returns BLANK.",
          ), "A share measure tested against slicer changes.", "DAX",
          "Selected Share =\nVAR SelectedSales = CALCULATE([Sales Amount], ALLSELECTED(Product[Category]))\nRETURN DIVIDE([Sales Amount], SelectedSales)"),
    Skill(POWER, "Compare year-over-year sales", "Calculate DAX growth against the same period last year.",
          "dax_utility", "DAX", (
              "Check that the marked date table is continuous, covers both years and actively filters sales.",
              "Inspect the calculation and test a complete month in Power BI Desktop. Prior sales of 80 and current sales of 100 should yield 25%.",
              "Check a missing or zero prior year, a blank current period and a filtered annual total. Compare equivalent periods for incomplete months.",
          ), "A growth measure with documented blank handling.", "DAX",
          """YoY Growth =
VAR CurrentSales = [Sales Amount]
VAR PriorSales = CALCULATE([Sales Amount], SAMEPERIODLASTYEAR('Date'[Date]))
RETURN IF(NOT ISBLANK(CurrentSales), DIVIDE(CurrentSales - PriorSales, PriorSales))"""),
    Skill(POWER, "Audit type conversion errors", "Use Power Query M to isolate invalid numeric values.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Locate the partition expression in TMDL. Copy the query into a test query in Power Query Editor.",
              "Replace Source with the preceding table step and set the locale to match the input. Keep the original value for diagnosis.",
              "Test 12.50, bad and null. Expect bad in the exception table. Check missing values separately.",
          ), "An exception query retaining the original source rows.", "Power Query M",
          '''let
    Parsed = Table.AddColumn(Source, "ParsedAmount", each try Number.FromText([Amount], "en-US")),
    Errors = Table.SelectRows(Parsed, each [ParsedAmount][HasError])
in
    Errors'''),
    Skill(POWER, "Handle missing source columns", "Make a Power Query M transformation tolerate optional schema changes.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Inspect the partition query and classify each input column as required or optional.",
              "In Power Query Editor, adapt Source to the previous step. Require OrderID and allow a missing Note.",
              "Test both fields present, Note missing and OrderID missing. Expect the original values, null notes and an explicit error respectively.",
          ), "A projection that preserves the expected output schema.", "Power Query M",
          '''if Table.HasColumns(Source, "OrderID") then
    Table.SelectColumns(Source, {"OrderID", "Note"}, MissingField.UseNull)
else
    error "Required column OrderID is missing"'''),
    Skill(POWER, "Review query folding", "Inspect Power Query M filters for source-side execution.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Find the partition query and identify the first step that changes row count or data types.",
              "In Power Query Editor, test an early filter on a datetime column with datetime parameters RangeStart and RangeEnd.",
              "Compare row counts and adjacent time windows. Check the native query or source diagnostics where available. Record folding as unknown if evidence is unavailable.",
          ), "A tested date filter and evidence of where it runs.", "Power Query M",
          "Table.SelectRows(Source, each [OrderTime] >= RangeStart and [OrderTime] < RangeEnd)"),
    Skill(POWER, "Track history with SCD Type 2", "Preserve historical dimension attributes when a customer changes region.",
          "modelling", "Modelling", (
              "Choose a stable customer ID and assign a unique surrogate key to each version in the warehouse.",
              "Close the old version when the new one starts. Match each sale to exactly one version using its transaction timestamp.",
              "Relate sales to the version key. Check that a sale on July 1 maps to key 102 and a June 30 sale to 101. Flag overlaps and gaps.",
          ), "A history table and a transaction lookup test.", "Data modelling",
          """Key  Customer  Region  ValidFrom   ValidTo (exclusive)
101  C7        West    2025-01-01  2025-07-01
102  C7        East    2025-07-01  null
Match when ValidFrom <= SaleTime and (ValidTo is null or SaleTime < ValidTo)"""),
    Skill(POWER, "Design bridge tables", "Model many-to-many membership without duplicating fact rows.",
          "modelling", "Modelling", (
              "Create one row per distinct customer and account pair. Verify both dimension keys are unique.",
              "Keep single-direction relationships from both dimensions to the bridge and from Account to Transactions. Apply the bridge account set inside the measure.",
              "Test two customers sharing one account worth 100. Each sees 100 and the combined total remains 100. Check unmapped accounts separately.",
          ), "A membership bridge and a distinct-account total.", "Data modelling",
          """Member Balance =
CALCULATE(
    [Balance],
    KEEPFILTERS(TREATAS(VALUES(Membership[AccountID]), Account[AccountID]))
)"""),
    Skill(POWER, "Validate dynamic RLS", "Test row-level security against a user-to-region mapping.",
          "modelling", "Modelling", (
              "Prepare an access table of approved UPN and region pairs. Check the active Region to Sales filter path.",
              "In Desktop apply the example role filter to Region in an import model. Restrict the Access table itself to the current user as well.",
              "Use View as with the role and test identities assigned zero, one and multiple regions. Verify an unmapped identity sees no rows and repeat with a Viewer in the service.",
          ), "An expected-versus-observed access matrix for test identities.", "Data modelling",
          """VAR Login = USERPRINCIPALNAME()
RETURN
    Region[RegionID] IN
    SELECTCOLUMNS(
        FILTER('Access', 'Access'[UPN] = Login),
        "Allowed", 'Access'[RegionID]
    )"""),
    Skill(POWER, "Plan incremental refresh", "Partition a large fact table by transaction time.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Inspect the partition query. In Power Query create datetime parameters RangeStart and RangeEnd and filter a matching datetime column.",
              "Verify source-side filtering and test adjacent windows. A row at midnight on the boundary must appear exactly once.",
              "In Desktop define retention and refresh periods that cover late arrivals. Compare initial and subsequent refresh counts in a test workspace.",
          ), "A refresh policy with boundary and late-arrival tests.", "Data modelling",
          "Table.SelectRows(Source, each [SaleTime] >= RangeStart and [SaleTime] < RangeEnd)"),
    Skill(POWER, "Evaluate composite models", "Choose storage modes for a mix of imported and DirectQuery data.",
          "modelling", "Modelling", (
              "List each table’s source, freshness target, grain and storage mode. Verify the proposed modes in Desktop.",
              "Trace filter paths across source groups. Check unmatched keys and compare grouped totals against each source.",
              "Use Performance Analyzer to compare a dimension-only visual and a mixed visual. Record timings and the data timestamp for each.",
          ), "A storage-mode decision backed by freshness and latency measurements.", "Data modelling",
          """Candidate layout
Product    Dual         Same SQL source as Sales
Sales      DirectQuery  Current transactions
Budget     Import       Monthly snapshot
Test       Actual vs budget by product and month"""),
    Skill(POWER, "Build virtual tables", "Count customers above a sales threshold in the current DAX context.",
          "dax_utility", "DAX", (
              "Start with distinct customer keys and exclude the blank member.",
              "Add the sales measure per customer and filter the temporary table before counting.",
              "In Desktop test amounts 900, 1000 and 1100. Expect two qualifying customers. Filter to the first customer and expect zero.",
          ), "A threshold measure tested at detail and total level.", "DAX",
          """Large Customers =
VAR Customers =
    ADDCOLUMNS(
        FILTER(VALUES(Customer[ID]), NOT ISBLANK(Customer[ID])),
        "@Amount", [Sales Amount]
    )
RETURN COALESCE(COUNTROWS(FILTER(Customers, [@Amount] >= 1000)), 0)"""),
    Skill(POWER, "Create calculation groups", "Reuse a prior-year calculation across explicit measures.",
          "dax_utility", "DAX", (
              "Choose two explicit measures and a continuous marked date table with an active fact relationship.",
              "In Desktop create a calculation group with Current and Prior Year items. Use SELECTEDMEASURE() for Current and the example for Prior Year.",
              "Place the group on matrix columns. Compare both measures with the previous year’s source totals and check the first year for blanks.",
          ), "Two reusable calculation items and a comparison matrix.", "DAX",
          """CALCULATE(
    SELECTEDMEASURE(),
    SAMEPERIODLASTYEAR('Date'[Date])
)"""),
    Skill(POWER, "Master advanced CALCULATE", "Control which DAX filters intersect and which are removed.",
          "dax_utility", "DAX", (
              "Define a measure for red sales across all brands while preserving date and category selections.",
              "Use KEEPFILTERS to intersect the colour selection and REMOVEFILTERS only on Brand.",
              "Test a blue-only slicer with a SUM base measure and expect blank. Select red and verify that brand rows repeat the same value while month changes still apply.",
          ), "A filter-context test matrix for colour, brand and month.", "DAX",
          """Red Sales All Brands =
CALCULATE(
    [Sales Amount],
    KEEPFILTERS(Product[Color] = "Red"),
    REMOVEFILTERS(Product[Brand])
)"""),
    Skill(POWER, "Build dense ranking", "Rank visible products by sales while respecting slicers.",
          "dax_utility", "DAX", (
              "Use unique product IDs on matrix rows and a fixed-decimal sales measure.",
              "Rank the selected IDs in descending order. Suppress totals and exclude blank sales.",
              "For values 90, 90 and 70 expect ranks 1, 1 and 2. Filter out both leaders and confirm 70 ranks first.",
          ), "A dynamic ranking measure with tie and total handling.", "DAX",
          """Product Rank =
IF(
    ISINSCOPE(Product[ID]) && NOT ISBLANK([Sales Amount]),
    RANKX(
        FILTER(ALLSELECTED(Product[ID]), NOT ISBLANK([Sales Amount])),
        [Sales Amount], , DESC, DENSE
    )
)"""),
    Skill(POWER, "Measure DAX performance", "Test a performance optimisation against the original measure.",
          "dax_utility", "DAX", (
              "Capture the slow visual query with Performance Analyzer. Record several baseline runs under the same filters and cache conditions.",
              "For a simple column sum, compare the candidate below with SUMX(Sales, Sales[Amount]). Keep both measures for testing.",
              "Compare blanks, totals and filtered rows. Repeat timings and report the median. Keep the baseline if there is no measurable improvement.",
          ), "A correctness check and measured before-and-after timings.", "DAX",
          "Candidate Sales = SUM(Sales[Amount])"),
    Skill(POWER, "Write custom functions", "Standardise nullable text keys in Power Query M.",
          "project_view", "TMDL · PBIR · PBIP", (
              "In Power Query create a blank query named CleanKey and paste the function in Advanced Editor.",
              "Call CleanKey on a sample column and preserve the original key for comparison.",
              "Test null, spaces and spaced lowercase text. Expect null, null and uppercase text. Check for key collisions before joining.",
          ), "A reusable key function and a collision check.", "Power Query M",
          '''(value as nullable text) as nullable text =>
let
    trimmed = Text.Trim(value)
in
    if trimmed = null or trimmed = "" then null else Text.Upper(trimmed, "en-US")'''),
    Skill(POWER, "Implement REST API pagination", "Collect numbered JSON pages until the API returns an empty items list.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Confirm the API uses one-based page numbers and returns an items array. Replace the example host and path. Configure credentials in data source settings.",
              "Test two populated pages followed by an empty page. The guard raises an error if page 101 still contains records.",
              "Compare row counts and distinct IDs with the source. Stop on API errors and adapt the loop for cursor-based endpoints.",
          ), "A bounded pagination query with a completeness check.", "Power Query M",
          '''let
    Fetch = (n as number) as list =>
        Json.Document(Web.Contents("https://example.com", [
            RelativePath = "items", Query = [page = Text.From(n)]
        ]))[items],
    Pages = List.Generate(
        () => [N = 1, Rows = Fetch(1)],
        each if List.IsEmpty([Rows]) then false
             else if [N] > 100 then error "Page limit exceeded" else true,
        each [N = [N] + 1, Rows = Fetch([N] + 1)],
        each [Rows]
    )
in
    Table.FromRecords(List.Combine(Pages))'''),
    Skill(POWER, "Use dynamic parameters", "Drive a Power Query date window from a refresh-time parameter.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Create a whole-number parameter DaysBack and use a date-typed OrderDate column. This example runs at refresh time.",
              "Anchor the window to the UTC date and include today. Reject nonpositive values.",
              "Test DaysBack equal to 1 and 7. Verify yesterday is excluded for 1 and future dates are always excluded.",
          ), "A parameterised rolling window with boundary tests.", "Power Query M",
          '''let
    Today = Date.From(DateTimeZone.RemoveZone(DateTimeZone.FixedUtcNow())),
    Start = Date.AddDays(Today, 1 - DaysBack)
in
    if DaysBack < 1 then error "DaysBack must be positive"
    else Table.SelectRows(Source, each [OrderDate] >= Start and [OrderDate] <= Today)'''),
    Skill(POWER, "Combine files from a folder", "Append CSV files with a consistent schema and keep the source filename.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Create a text parameter FolderPath for a folder of UTF-8 comma-delimited files. Include only the intended subfolders.",
              "Promote headers separately for each file and require OrderID and Amount before appending.",
              "Test two files with reordered columns and a third missing Amount. Verify counts by filename and confirm the incomplete file raises an error.",
          ), "A combined table with per-file reconciliation.", "Power Query M",
          '''let
    Files = Table.SelectRows(Folder.Files(FolderPath), each Text.Lower([Extension]) = ".csv"),
    Read = (file as record) =>
        let
            Data = Csv.Document(file[Content], [Delimiter = ",", Encoding = 65001]),
            Headers = Table.PromoteHeaders(Data),
            Required = Table.SelectColumns(Headers, {"OrderID", "Amount"})
        in Table.AddColumn(Required, "File", each file[Name], type text)
in
    Table.Combine(List.Transform(Table.ToRecords(Files), Read))'''),
    Skill(POWER, "Build reusable transformations", "Apply a shared table transformation to multiple staging queries.",
          "project_view", "TMDL · PBIR · PBIP", (
              "Create a blank function query named PrepareOrders. Require text OrderID and a numeric or parseable Amount.",
              "Invoke PrepareOrders on each staging table before appending. Set the culture to match the source files.",
              "Verify row counts, trimmed IDs and amount totals. Run the function twice on the same output and check that values stay unchanged.",
          ), "A shared transformation with input and output checks.", "Power Query M",
          '''(orders as table) as table =>
let
    Typed = Table.TransformColumnTypes(orders, {{"OrderID", type text}, {"Amount", type number}}, "en-US"),
    Clean = Table.TransformColumns(Typed, {{"OrderID", Text.Trim, type text}})
in
    Clean'''),
    *PROJECT_SKILLS,
    *NOTEBOOK_SKILLS,
)


def topics(area):
    return list(dict.fromkeys(s.topic for s in SKILLS if s.topic and area in ("All", s.area)))


def search_skills(area, query, topic="All"):
    terms = query.casefold().split()
    matches = []
    for skill in SKILLS:
        if area not in ("All", skill.area) or topic not in ("All", skill.topic):
            continue
        aliases = "mcode m code" if skill.topic == "Power Query M" else ""
        text = " ".join((skill.topic, aliases, skill.area, skill.title, skill.goal,
                         *skill.steps, skill.result, skill.example)).casefold()
        if all(term in text for term in terms):
            matches.append(skill)
    # Put dedicated guides ahead of passing references to a topic.
    if terms:
        matches.sort(key=lambda skill: skill.topic.casefold() != " ".join(terms))
    return matches


def skill_archive(skills):
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for skill in skills:
            archive.writestr(f"{skill.slug}/SKILL.md", skill.markdown())
            if skill.page is None:
                archive.writestr(f"{skill.slug}/{skill.slug}.ipynb", skill.notebook())
    return buffer.getvalue()
