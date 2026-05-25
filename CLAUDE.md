# PyLegend — Codebase Notes

## Overview

PyLegend (v1.1.0, Python 3.9–3.13, Poetry) is a client for the FINOS Legend data-management
platform. It builds queries as **TDS frames** (tabular data structures) and push-down executes
them against a Legend server. The codebase is organized around **three parallel query-building
APIs** — a **pandas-style API**, a **LegendQL API**, and a **legacy API** — each replicated
across the same set of layers:

- `core/language` — expression/function vocabulary
- `core/tds` — frame types & result handling
- `extensions/tds` — concrete frame implementations

The top-level `__init__.py` exports one client per active API (`legendql_api_tds_client`,
`legacy_api_tds_client`; pandas is present internally), connection/auth primitives
(`LegendClient`, `AuthScheme` variants), project coordinates, and expression helpers.

## Directory layout (by API)

| Directory                          | pandas API | LegendQL API | legacy API | Shared / API-agnostic |
|------------------------------------|:----------:|:------------:|:----------:|:----------------------|
| `core/language/pandas_api`         | ✔          |              |            | |
| `core/language/legendql_api`       |            | ✔            |            | |
| `core/language/legacy_api`         |            |              | ✔          | |
| `core/language/shared`             |            |              |            | shared expr primitives/operations |
| `core/tds/pandas_api`              | ✔          |              |            | |
| `core/tds/legendql_api`            |            | ✔            |            | |
| `core/tds/legacy_api`              |            |              | ✔          | |
| `core/tds/abstract`                |            |              |            | base/applied/input frame ABCs |
| `core/tds/result_handler`          |            |              |            | result→output serializers (shared, API-agnostic) |
| `extensions/tds/{pandas,legendql,legacy}_api` | ✔ | ✔ | ✔ | concrete frame impls per API |
| `extensions/tds/abstract`          |            |              |            | shared concrete base |
| `extensions/tds/result_handler`    |            |              |            | concrete result handlers (pandas, Arrow) |
| `core/database`, `core/sql`        |            |              |            | SQL generation (sql_to_string) |
| `core/request`                     |            |              |            | `LegendClient`, auth, `ResponseReader` |
| `samples/{pandas,legendql}_api`    | ✔          | ✔            |            | runnable examples |

## Serialization architecture

All three APIs **share one serializer set** in `core/tds/result_handler/` (+ `extensions/tds/result_handler/`).
Serialization is API-agnostic: handlers implement `ResultHandler[R]` (ABC) with
`handle_result(frame: PyLegendTdsFrame, result: ResponseReader) -> R`, operating only on the
abstract frame (`.columns()`) and the streamed JSON response. Existing handlers: `ToString`,
`ToJsonFile`, `ToCsvFile` (core) and `ToPandasDf` + `ToArrowTable` (extensions). Frames expose convenience
`execute_frame_to_*` / `to_pandas` wrappers; `execute_frame(handler)` is the common entry point.
Formats: JSON + CSV + pandas + **Arrow** (`frame.to_arrow()` → `pyarrow.Table`; see "Arrow Serializer
project" below). `pyarrow` is a core dependency.

## Type / schema system

Columns are `TdsColumn` (`core/tds/tds_column.py`): `get_name()`, `get_type() -> str`. Concrete
kinds: `PrimitiveTdsColumn` (wraps a 23-member `PrimitiveType` enum) and `EnumTdsColumn` (enum
type name + allowed values). Schema is parsed from server JSON by `tds_columns_from_json`.

## pylegend → Arrow type mapping

(pandas dtype = what the existing `ToPandasDfResultHandler` uses, for width cross-checking)

| pylegend type | pandas dtype | Arrow type | Notes |
|---------------|--------------|------------|-------|
| `Boolean`   | `boolean` | `bool_()` | |
| `String`    | `object`  | `string()` | |
| `Varchar`   | `object`  | `string()` | |
| `Integer`   | `Int64`   | `int64()` | Legend default integer is 64-bit |
| `Int`       | `Int32`   | `int32()` | |
| `UInt`      | `UInt32`  | `uint32()` | |
| `TinyInt`   | `Int8`    | `int8()` | |
| `UTinyInt`  | `UInt8`   | `uint8()` | |
| `SmallInt`  | `Int16`   | `int16()` | |
| `USmallInt` | `UInt16`  | `uint16()` | |
| `BigInt`    | `Int64`   | `int64()` | |
| `UBigInt`   | `UInt64`  | `uint64()` | |
| `Float`     | `Float64` | `float64()` | |
| `Double`    | `Float64` | `float64()` | |
| `Float4`    | `Float32` | `float32()` | |
| `StrictDate`| datetime  | `date32()` | pure calendar date |
| `DateTime`  | datetime  | `timestamp('ns')` | `ns` settled; tz follows source (tz-aware UTC for `+0000` data, like pandas) |
| `Timestamp` | datetime  | `timestamp('ns')` | `ns` settled; tz follows source (as `DateTime`) |

### Types that DON'T map cleanly to Arrow (resolved handling)

| pylegend type | Problem | Resolved handling |
|---------------|---------|--------------------|
| `Decimal`, `Numeric` | Arrow `decimal128/256` need fixed precision & scale; `TdsColumn` carries neither (pandas punts to Python `Decimal`/`object`). | **`string()` (lossless) default**; `decimal128` opt-in via `decimal_as_string=False`. |
| `Number` | Abstract numeric supertype (int or float); pandas → `Float64`. | `float64()` default; lossy for ints > 2^53 (matches pandas). |
| `Date` | Legend `Date` is date-or-datetime ambiguous; pandas → `to_datetime`. | `timestamp('ns')` (safe superset, same parse path as `DateTime`); config can pick `date32`. |
| `LatestDate` | Pure-language sentinel ("latest possible date"); absent from the pandas map — not a real value type. | **Raise a clear error.** The pandas handler also raises (uncovered `else` branch); it never appears in real result schemas, so don't fabricate a value. |
| `EnumTdsColumn` | Not a primitive; pandas → `object`. | **`string()` default** (matches pandas); `dictionary(int32, string)` opt-in via `enum_as_dictionary=True`. Branch on type — `EnumTdsColumn` is not a `PrimitiveTdsColumn`. |

## Arrow Serializer project — status & decisions

**Goal:** add a serializer that turns a Legend query result into a `pyarrow.Table`, exposed as
`frame.to_arrow()` / `execute_frame_to_arrow(...)`, mirroring the pandas path. Works identically
across all three APIs because serialization is API-agnostic (see "Serialization architecture").

This section is the high-level project memory for the Arrow serializer: the goal, the settled
design decisions, and the files involved.

### Current status

- **Phase: implemented.** Handler + frame seam + tests written; `frame.to_arrow()` works.
- Verified locally: mypy (strict) clean, flake8 (max-line 127) clean, 13 server-free unit tests pass.
- Not yet verified: the server-backed integration tests (need `JAVA_HOME` + the built Legend jar —
  they run in CI, not reproducible in a bare local env).
- All six architecture decisions are **settled** (below).

### Settled decisions (all six)

1. **Decimal/Numeric** → `string()` lossless default; `decimal128(precision, scale)` opt-in via `decimal_as_string=False`.
2. **LatestDate** → **raise a clear error** (don't fabricate a value; matches pandas, never appears in results).
3. **EnumTdsColumn** → `string()` default; `dictionary(int32, string)` opt-in via `enum_as_dictionary=True`.
4. **pyarrow dependency** → **core (non-optional)**, like `pandas`/`numpy`. Plain top-level
   `import pyarrow as pa  # type: ignore`, `ArrowReadConfig` as a normal default arg, handler exported
   from `result_handler/__init__.py`. A mirror of the pandas path; no extras/lazy machinery.
   (We first chose an optional extra, then reversed to core for simplicity once the ~40-100MB size
   cost was accepted given pandas+numpy are already bundled.)
5. **Frame method placement** → **Option A**: implement `execute_frame_to_arrow` once in `BaseTdsFrame`
   (all frames inherit it). The pandas API redundantly re-implements `execute_frame_to_pandas_df` in
   `PandasApiBaseTdsFrame`, `Series`, and `GroupbySeries`, but those get **no** Arrow twin.
6. **DateTime/Timestamp unit** → `timestamp('ns')`; timezone follows the source (tz-aware UTC for
   offset-bearing data, tz-naive otherwise) to stay consistent with the pandas path. Temporal column
   types are inferred from the data; the static empty-result schema defaults to tz-naive `ns`.

### Key brainstorming conclusion — the `ns` decision and its trap

Driving fact: the target data sources carry **genuine nanosecond-precision timestamps**, so a
`timestamp('us')` column would silently truncate the last three fractional digits on every value —
hence `ns` is required. (`ns` also round-trips exactly with the pandas path, which already produces
`datetime64[ns]`.)

**The trap (non-obvious):** picking `ns` is necessary but not sufficient. Python's `datetime.datetime`
has only **microsecond** resolution — so the naive parse `ISO string → datetime →
pa.array(type=timestamp('ns'))` loses the nanoseconds *before* they reach Arrow, even though the
column is typed `ns`. **Required fix:** the parse must skip Python `datetime` — use
`pd.to_datetime(...)` (pandas is core) to go straight to int64-ns `datetime64[ns]`, then hand to
Arrow zero-copy; an equivalent int64-ns construction is fine, a path through `datetime` is not.
**Range caveat:** `timestamp('ns')` spans ≈ **1677-09-21 → 2262-04-11**; confirm far-future dates fit.

### Open / deferred

- No open architecture decisions remain.
- Out of scope this iteration (non-goals): Arrow IPC/Feather/Parquet file output, Arrow Flight
  streaming, zero-copy from the server, changing the server wire format (still streamed JSON).

### Files changed (as implemented)

1. **New** `extensions/tds/result_handler/to_arrow_table_result_handler.py` — `ToArrowTableResultHandler(ResultHandler["pa.Table"])`
   + `ArrowReadConfig` (`rows_per_batch`, `decimal_as_string=True`, `enum_as_dictionary=False`,
   `decimal_precision/scale`, `parse_float_as_decimal`). Mirrors `ToPandasDfResultHandler`: batched
   `ijson.items(result, "result.rows.item.values")` stream, `PrimitiveType → pa.DataType` map (module-level
   `COLUMN_TYPE_ARROW_MAP`), column-major batch slicing, `pa.Table.from_batches(...)`, empty result →
   `schema.empty_table()`. Temporal columns parse via `pd.to_datetime` → `pa.Array.from_pandas(type=ns)`
   (date32 via `.cast`); timezone is preserved (tz-aware UTC for `+0000` data) to match the pandas
   path, so temporal column types are inferred from the batches. **Core seam.**
2. `extensions/tds/result_handler/__init__.py` — exports `ToArrowTableResultHandler` + `ArrowReadConfig`.
3. `core/tds/tds_frame.py` — abstract `execute_frame_to_arrow(...)` + convenience `to_arrow()`; plain
   top-level `import pyarrow as pa  # type: ignore` and `ArrowReadConfig` default arg.
4. `core/tds/abstract/frames/base_tds_frame.py` (`BaseTdsFrame`) — the single concrete `execute_frame_to_arrow` (Option A).
5. `pyproject.toml` — `pyarrow` as a **core** dep (version split `>=14` / `>=18` for py3.13).
6. `tests/core/language/shared/__init__.py` — `execute_frame_to_arrow` stub added to `TestTableSpecInputFrame`
   (it implements `PyLegendTdsFrame` directly, not via `BaseTdsFrame`; without the stub ~90 unit tests fail to collect).
7. **New** `tests/extensions/tds/result_handler/test_to_arrow_table_result_handler.py` — server-backed
   integration tests (person/trade/product, batching invariance, all-API-surface seam) **plus** server-free
   unit tests (full type map, nulls, empty, nanosecond fidelity, tz preserved/offsetless, decimal string/decimal128,
   enum string/dictionary, LatestDate-raises). The server-free class covers the edge branches sample data never hits.

### How to run the tests locally

The integration tests need `JAVA_HOME` + the built Legend jar (CI builds it via Maven). Without a server,
run just the server-free coverage: `pytest tests/extensions/tds/result_handler/test_to_arrow_table_result_handler.py
-k "TypeMapping or SpecialCases"`. Lint/type as CI does: `flake8 ... --max-line-length=127` and
`mypy ... --config-file=./.github/workflows/typing/config.cfg`.
