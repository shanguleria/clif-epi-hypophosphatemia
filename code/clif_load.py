"""DuckDB views over CLIF tables, named and shaped by definitions.yaml.

Each view exposes only the declared columns under their logical names. Naive timestamps are read
as site-local time (config `timezone`); the session runs in UTC so interval math is unambiguous.
Tables listed under `outlier_ranges` have out-of-range values (and, where a unit column is given,
values in another unit) set to NULL, as clifpy's outlier handler does; the row is kept. A table's
ranges are either per category of one value column, or per column (`columns:`).
"""
from pathlib import Path

import duckdb

READERS = {"parquet": "read_parquet", "csv": "read_csv_auto"}
NAIVE_TS = {"TIMESTAMP", "TIMESTAMP_NS", "TIMESTAMP_MS", "TIMESTAMP_S"}


def _quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def connect(cfg, defs, tables):
    reader = READERS.get(cfg["filetype"])
    if reader is None:
        raise ValueError(f"filetype must be one of {sorted(READERS)}, got {cfg['filetype']!r}")
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    for table in tables:
        spec = defs(f"tables.{table}")
        path = Path(cfg["data_directory"]) / f"clif_{spec['file']}.{cfg['filetype']}"
        if not path.is_file():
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
    return con


def _blank_column_outliers(con, rule, table, raw, columns):
    """Ranges that apply to a whole column, e.g. a flow rate, whatever the row's category."""
    select = []
    for col in columns:
        if col in rule["columns"]:
            low, high = float(rule["columns"][col]["min"]), float(rule["columns"][col]["max"])
            select.append(f"CASE WHEN {col} NOT BETWEEN {low} AND {high} THEN NULL ELSE {col} END AS {col}")
        else:
            select.append(col)
    con.execute(f"CREATE VIEW {table} AS SELECT {', '.join(select)} FROM {raw}")


def _out_of_unit(rule):
    if "unit_column" not in rule:
        return "false"
    return f"r.unit IS NOT NULL AND lower(trim(t.{rule['unit_column']})) IS DISTINCT FROM r.unit"


def _blank_outliers(con, rule, table, raw, columns):
    category, value = rule["category_column"], rule["value_column"]
    con.execute(f"CREATE TABLE ranges_{table} (category VARCHAR, low DOUBLE, high DOUBLE, unit VARCHAR)")
    con.executemany(f"INSERT INTO ranges_{table} VALUES (?, ?, ?, ?)",
                    [(cat, r["min"], r["max"], r.get("unit")) for cat, r in rule["ranges"].items()])
    blank = f"""CASE WHEN r.category IS NOT NULL
                      AND (t.{value} NOT BETWEEN r.low AND r.high OR ({_out_of_unit(rule)}))
                     THEN NULL ELSE t.{value} END AS {value}"""
    select = [blank if col == value else f"t.{col}" for col in columns]
    con.execute(f"""CREATE VIEW {table} AS SELECT {', '.join(select)}
                    FROM {raw} t LEFT JOIN ranges_{table} r ON r.category = t.{category}""")


def outlier_counts(con, defs, tables):
    """Per table and category: values blanked as out of range, and in-range values blanked for unit."""
    counts = {}
    for table in tables:
        if not defs.has(f"outlier_ranges.{table}"):
            continue
        rule = defs(f"outlier_ranges.{table}")
        if "columns" in rule:
            for col, r in rule["columns"].items():
                counts[f"outliers.{table}.{col}.out_of_range"] = con.execute(
                    f"SELECT count_if({col} NOT BETWEEN ? AND ?) FROM raw_{table}", [r["min"], r["max"]]).fetchone()[0]
            continue
        category, value = rule["category_column"], rule["value_column"]
        found = dict((row[0], row[1:]) for row in con.execute(f"""
            SELECT r.category,
                   count_if(t.{value} NOT BETWEEN r.low AND r.high),
                   count_if(t.{value} BETWEEN r.low AND r.high AND ({_out_of_unit(rule)}))
            FROM raw_{table} t JOIN ranges_{table} r ON r.category = t.{category}
            WHERE t.{value} IS NOT NULL
            GROUP BY r.category""").fetchall())
        for cat in rule["ranges"]:
            out_of_range, wrong_unit = found.get(cat, (0, 0))
            counts[f"outliers.{table}.{cat}.out_of_range"] = out_of_range
            if "unit_column" in rule:
                counts[f"outliers.{table}.{cat}.wrong_unit"] = wrong_unit
    return counts
