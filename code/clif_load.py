"""DuckDB views over CLIF tables, named and shaped by definitions.yaml.

Each view exposes only the declared columns under their logical names. Naive timestamps are read
as site-local time (config `timezone`); the session runs in UTC so interval math is unambiguous.
Tables listed under `outlier_ranges` have out-of-range values (and, where a unit column is given,
values in a unit not listed for their category) set to NULL, as clifpy's outlier handler does; the
row is kept. A table's ranges are either per category of one value column, or per column (`columns:`);
a column with `percent_above` is rescaled from percent first.
A table marked `optional` that the site lacks is skipped; steps check `loaded` before using it.
"""
from pathlib import Path

import duckdb

READERS = {"parquet": "read_parquet", "csv": "read_csv_auto"}
NAIVE_TS = {"TIMESTAMP", "TIMESTAMP_NS", "TIMESTAMP_MS", "TIMESTAMP_S"}


def _quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def connect(cfg, defs, tables):
    """Returns the connection and the tables loaded (all of `tables`, less optional ones not found)."""
    reader = READERS.get(cfg["filetype"])
    if reader is None:
        raise ValueError(f"filetype must be one of {sorted(READERS)}, got {cfg['filetype']!r}")
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    loaded = []
    for table in tables:
        spec = defs(f"tables.{table}")
        path = Path(cfg["data_directory"]) / f"clif_{spec['file']}.{cfg['filetype']}"
        if not path.is_file():
            if spec.get("optional"):
                continue
            raise FileNotFoundError(f"{table}: expected {path}")
        src = f"{reader}({_quote(path)})"
        types = dict(con.execute(f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM {src})").fetchall())
        rename = spec.get("rename") or {}
        physical = {col: rename.get(col, col) for col in spec["columns"]}
        missing = [p for p in physical.values() if p not in types]
        if missing:
            raise KeyError(f"{path.name} lacks columns {missing} (has {sorted(types)})")
        select = []
        for col, phys in physical.items():
            expr = f'"{phys}"'
            if types[phys] in NAIVE_TS:
                expr = f"timezone({_quote(cfg['timezone'])}, CAST({expr} AS TIMESTAMP))"
            select.append(f"{expr} AS {col}")
        raw = f"raw_{table}"
        con.execute(f"CREATE VIEW {raw} AS SELECT {', '.join(select)} FROM {src}")
        if not defs.has(f"outlier_ranges.{table}"):
            con.execute(f"CREATE VIEW {table} AS SELECT * FROM {raw}")
        elif "columns" in defs(f"outlier_ranges.{table}"):
            _blank_column_outliers(con, defs(f"outlier_ranges.{table}"), table, raw, list(physical))
        else:
            _blank_outliers(con, defs(f"outlier_ranges.{table}"), table, raw, list(physical))
        loaded.append(table)
    return con, loaded


def _rescaled(col, spec):
    """The column with values above `percent_above` (e.g. FiO2 charted as 40) divided by 100."""
    if "percent_above" not in spec:
        return col
    return f"CASE WHEN {col} > {float(spec['percent_above'])} THEN {col} / 100 ELSE {col} END"


def _blank_column_outliers(con, rule, table, raw, columns):
    """Ranges that apply to a whole column, e.g. a flow rate, whatever the row's category."""
    select = []
    for col in columns:
        if col in rule["columns"]:
            spec = rule["columns"][col]
            value, low, high = _rescaled(col, spec), float(spec["min"]), float(spec["max"])
            select.append(f"CASE WHEN {value} NOT BETWEEN {low} AND {high} THEN NULL ELSE {value} END AS {col}")
        else:
            select.append(col)
    con.execute(f"CREATE VIEW {table} AS SELECT {', '.join(select)} FROM {raw}")


def _range_rows(rule):
    """(category, unit, low, high): one row per category, or one per unit for a category with `units:`."""
    for category, r in rule["ranges"].items():
        for unit, bounds in (r["units"].items() if "units" in r else [(r.get("unit"), r)]):
            yield category, unit, float(bounds["min"]), float(bounds["max"])


def _matched(rule, table, raw):
    """Each row with `k` (its category has ranges) and `r` (the range for its unit; NULL if the unit
    is not one listed)."""
    unit = f"(r.unit IS NULL OR r.unit = lower(trim(t.{rule['unit_column']})))" if "unit_column" in rule \
        else "r.unit IS NULL"
    category = rule["category_column"]
    return f"""{raw} t
               LEFT JOIN (SELECT DISTINCT category FROM ranges_{table}) k ON k.category = t.{category}
               LEFT JOIN ranges_{table} r ON r.category = t.{category} AND {unit}"""


def _blank_outliers(con, rule, table, raw, columns):
    value = rule["value_column"]
    con.execute(f"CREATE TABLE ranges_{table} (category VARCHAR, unit VARCHAR, low DOUBLE, high DOUBLE)")
    con.executemany(f"INSERT INTO ranges_{table} VALUES (?, ?, ?, ?)", list(_range_rows(rule)))
    blank = f"""CASE WHEN k.category IS NOT NULL AND (r.category IS NULL OR t.{value} NOT BETWEEN r.low AND r.high)
                     THEN NULL ELSE t.{value} END AS {value}"""
    select = [blank if col == value else f"t.{col}" for col in columns]
    con.execute(f"CREATE VIEW {table} AS SELECT {', '.join(select)} FROM {_matched(rule, table, raw)}")


def outlier_counts(con, defs, tables):
    """Per table and category: values blanked as out of range, and values blanked for their unit."""
    counts = {}
    for table in tables:
        if not defs.has(f"outlier_ranges.{table}"):
            continue
        rule = defs(f"outlier_ranges.{table}")
        if "columns" in rule:
            # count(*) FILTER always returns a number; count_if returned NULL for a column with no values.
            for col, r in rule["columns"].items():
                counts[f"outliers.{table}.{col}.out_of_range"] = con.execute(
                    f"SELECT count(*) FILTER (WHERE {_rescaled(col, r)} NOT BETWEEN ? AND ?) FROM raw_{table}",
                    [r["min"], r["max"]]).fetchone()[0]
                if "percent_above" in r:
                    counts[f"outliers.{table}.{col}.rescaled"] = con.execute(
                        f"SELECT count(*) FILTER (WHERE {col} > ?) FROM raw_{table}",
                        [r["percent_above"]]).fetchone()[0]
            continue
        value = rule["value_column"]
        found = dict((row[0], row[1:]) for row in con.execute(f"""
            SELECT k.category,
                   count_if(r.category IS NOT NULL AND t.{value} NOT BETWEEN r.low AND r.high),
                   count_if(r.category IS NULL)
            FROM {_matched(rule, table, f"raw_{table}")}
            WHERE k.category IS NOT NULL AND t.{value} IS NOT NULL
            GROUP BY k.category""").fetchall())
        for category in rule["ranges"]:
            out_of_range, wrong_unit = found.get(category, (0, 0))
            counts[f"outliers.{table}.{category}.out_of_range"] = out_of_range
            if "unit_column" in rule:
                counts[f"outliers.{table}.{category}.wrong_unit"] = wrong_unit
    return counts
