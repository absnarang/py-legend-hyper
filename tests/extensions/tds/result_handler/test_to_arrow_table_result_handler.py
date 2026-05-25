# Copyright 2025 Goldman Sachs
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import json
import datetime
import pytest
import pandas as pd
import pyarrow as pa  # type: ignore
from tests.test_helpers.test_legend_service_frames import (
    simple_person_service_frame_legacy_api,
    simple_person_service_frame_pandas_api,
    simple_person_service_frame_legendql_api,
    simple_trade_service_frame_legacy_api,
    simple_product_service_frame_legacy_api,
)
from pylegend.core.tds.tds_frame import PyLegendTdsFrame, FrameToSqlConfig, FrameToPureConfig
from pylegend.core.tds.tds_column import (
    TdsColumn,
    PrimitiveTdsColumn,
    PrimitiveType,
    EnumTdsColumn,
)
from pylegend.core.request.response_reader import ResponseReader
from pylegend.core.tds.result_handler.result_handler import ResultHandler
from pylegend.extensions.tds.result_handler.to_arrow_table_result_handler import (
    ToArrowTableResultHandler,
    ArrowReadConfig,
)
from pylegend._typing import (
    PyLegendDict,
    PyLegendList,
    PyLegendOptional,
    PyLegendSequence,
    PyLegendUnion,
)


# ---------------------------------------------------------------------------
# Server-free test doubles. The handler only depends on `frame.columns()` and a
# byte-stream `result`, so these let us exercise the full serialization logic
# (type map + special cases) without the Legend test server.
# ---------------------------------------------------------------------------

class _FakeFrame(PyLegendTdsFrame):
    def __init__(self, columns: PyLegendSequence[TdsColumn]) -> None:
        self.__columns = list(columns)

    def columns(self) -> PyLegendSequence[TdsColumn]:
        return [c.copy() for c in self.__columns]

    def to_sql_query(self, config: FrameToSqlConfig = FrameToSqlConfig()) -> str:
        raise NotImplementedError()  # pragma: no cover

    def to_pure_query(self, config: FrameToPureConfig = FrameToPureConfig()) -> str:
        raise NotImplementedError()  # pragma: no cover

    def execute_frame(self, result_handler, chunk_size=None):  # type: ignore
        raise NotImplementedError()  # pragma: no cover

    def execute_frame_to_string(self, chunk_size: PyLegendOptional[int] = None) -> str:
        raise NotImplementedError()  # pragma: no cover

    def execute_frame_to_pandas_df(self, chunk_size=None, pandas_df_read_config=None):  # type: ignore
        raise NotImplementedError()  # pragma: no cover

    def execute_frame_to_arrow(self, chunk_size=None, arrow_read_config=None):  # type: ignore
        raise NotImplementedError()  # pragma: no cover


def _response(rows: PyLegendSequence[PyLegendSequence[object]]) -> ResponseReader:
    payload = {"result": {"rows": [{"values": list(r)} for r in rows]}}
    return ResponseReader(iter([json.dumps(payload).encode("utf-8")]))


def _handle(
        columns: PyLegendSequence[TdsColumn],
        rows: PyLegendSequence[PyLegendSequence[object]],
        config: ArrowReadConfig = ArrowReadConfig(),
) -> "pa.Table":
    handler: ResultHandler["pa.Table"] = ToArrowTableResultHandler(config)
    return handler.handle_result(_FakeFrame(columns), _response(rows))


def _prim(name: str, _type: PrimitiveType) -> PrimitiveTdsColumn:
    return PrimitiveTdsColumn(name, _type)


# ---------------------------------------------------------------------------
# Server-backed integration tests (mirror test_to_pandas_df_result_handler.py).
# ---------------------------------------------------------------------------

class TestToArrowTableResultHandlerIntegration:

    def test_to_arrow_person_service(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        frame = simple_person_service_frame_legacy_api(legend_test_server["engine_port"])
        table = frame.execute_frame_to_arrow()

        assert table.schema.names == ["First Name", "Last Name", "Age", "Firm/Legal Name"]
        assert table.schema.field("First Name").type == pa.string()
        assert table.schema.field("Last Name").type == pa.string()
        assert table.schema.field("Age").type == pa.int64()
        assert table.schema.field("Firm/Legal Name").type == pa.string()
        assert table.to_pydict() == {
            "First Name": ["Peter", "John", "John", "Anthony", "Fabrice", "Oliver", "David"],
            "Last Name": ["Smith", "Johnson", "Hill", "Allen", "Roberts", "Hill", "Harris"],
            "Age": [23, 22, 12, 22, 34, 32, 35],
            "Firm/Legal Name": ["Firm X", "Firm X", "Firm X", "Firm X", "Firm A", "Firm B", "Firm C"],
        }

    def test_to_arrow_person_service_rows_per_batch_config(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        frame = simple_person_service_frame_legacy_api(legend_test_server["engine_port"])
        batched = frame.execute_frame_to_arrow(arrow_read_config=ArrowReadConfig(rows_per_batch=1))
        whole = frame.execute_frame_to_arrow()
        # Batching is an internal detail: the assembled table must be identical.
        assert batched.equals(whole)
        assert batched.schema == whole.schema

    def test_to_arrow_trade_service_dates_and_datetimes(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        frame = simple_trade_service_frame_legacy_api(legend_test_server["engine_port"])
        table = frame.take(4).execute_frame_to_arrow()

        assert table.schema.field("Id").type == pa.int64()
        assert table.schema.field("Date").type == pa.date32()
        assert table.schema.field("Quantity").type == pa.float64()
        # Server emits the offset +0000, so (like the pandas path) the column is tz-aware UTC.
        assert table.schema.field("Settlement Date Time").type == pa.timestamp("ns", tz="UTC")
        assert table.schema.field("Product/Name").type == pa.string()

        result = table.to_pydict()
        assert result["Id"] == [1, 2, 3, 4]
        assert result["Quantity"] == [25.0, 320.0, 11.0, 23.0]
        assert result["Date"] == [
            datetime.date(2014, 12, 1),
            datetime.date(2014, 12, 1),
            datetime.date(2014, 12, 1),
            datetime.date(2014, 12, 2),
        ]
        utc = datetime.timezone.utc
        assert result["Settlement Date Time"] == [
            datetime.datetime(2014, 12, 2, 21, 0, 0, tzinfo=utc),
            datetime.datetime(2014, 12, 2, 21, 0, 0, tzinfo=utc),
            datetime.datetime(2014, 12, 2, 21, 0, 0, tzinfo=utc),
            datetime.datetime(2014, 12, 3, 21, 0, 0, tzinfo=utc),
        ]

    def test_to_arrow_matches_pandas_for_tz_aware_datetimes(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        # The Arrow and pandas paths must agree on tz-aware timestamps.
        frame = simple_trade_service_frame_legacy_api(legend_test_server["engine_port"])
        arrow_table = frame.take(4).execute_frame_to_arrow()
        df = frame.take(4).execute_frame_to_pandas_df()
        col = "Settlement Date Time"
        # pandas produces datetime64[ns, UTC]; Arrow -> from_pandas of that is timestamp('ns', tz=UTC).
        assert str(df[col].dtype) == "datetime64[ns, UTC]"
        assert arrow_table.schema.field(col).type == pa.timestamp("ns", tz="UTC")
        assert arrow_table.column(col).to_pylist() == list(df[col])

    def test_to_arrow_product_service_nulls(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        frame = simple_product_service_frame_legacy_api(legend_test_server["engine_port"])
        table = frame.execute_frame_to_arrow(arrow_read_config=ArrowReadConfig(rows_per_batch=1))

        assert table.schema.names == ["Name", "Synonyms/Name", "Synonyms/Type"]
        assert table.to_pydict() == {
            "Name": ["Firm X", "Firm X", "Firm A", "Firm A", "Firm C", "Firm C", "Firm D"],
            "Synonyms/Name": ["CUSIP1", "ISIN1", "CUSIP2", "ISIN2", "CUSIP3", "ISIN3", None],
            "Synonyms/Type": ["CUSIP", "ISIN", "CUSIP", "ISIN", "CUSIP", "ISIN", None],
        }

    def test_to_arrow_all_api_surfaces_share_seam(
            self,
            legend_test_server: PyLegendDict[str, PyLegendUnion[int, ]],
    ) -> None:
        port = legend_test_server["engine_port"]
        # to_arrow() is implemented once in BaseTdsFrame; prove every API
        # surface (legacy, pandas, LegendQL) resolves it to the same table.
        legacy = simple_person_service_frame_legacy_api(port).to_arrow()
        pandas_api = simple_person_service_frame_pandas_api(port).to_arrow()
        legendql = simple_person_service_frame_legendql_api(port).to_arrow()
        assert legacy.equals(pandas_api)
        assert legacy.equals(legendql)


# ---------------------------------------------------------------------------
# Server-free unit tests: type map + special cases (also cover branches the
# sample-data integration tests never reach: LatestDate, decimal128, enum
# dictionary, empty result, nanosecond fidelity).
# ---------------------------------------------------------------------------

class TestToArrowTableResultHandlerTypeMapping:

    def test_clean_primitive_type_map(self) -> None:
        columns = [
            _prim("bool", PrimitiveType.Boolean),
            _prim("str", PrimitiveType.String),
            _prim("varchar", PrimitiveType.Varchar),
            _prim("integer", PrimitiveType.Integer),
            _prim("bigint", PrimitiveType.BigInt),
            _prim("int", PrimitiveType.Int),
            _prim("uint", PrimitiveType.UInt),
            _prim("tinyint", PrimitiveType.TinyInt),
            _prim("utinyint", PrimitiveType.UTinyInt),
            _prim("smallint", PrimitiveType.SmallInt),
            _prim("usmallint", PrimitiveType.USmallInt),
            _prim("ubigint", PrimitiveType.UBigInt),
            _prim("float", PrimitiveType.Float),
            _prim("double", PrimitiveType.Double),
            _prim("number", PrimitiveType.Number),
            _prim("float4", PrimitiveType.Float4),
        ]
        rows = [[
            True, "a", "b", 1, 2, 3, 4, 5, 6, 7, 8, 9, 1.5, 2.5, 3.5, 4.5
        ]]
        table = _handle(columns, rows)
        expected_types = {
            "bool": pa.bool_(),
            "str": pa.string(),
            "varchar": pa.string(),
            "integer": pa.int64(),
            "bigint": pa.int64(),
            "int": pa.int32(),
            "uint": pa.uint32(),
            "tinyint": pa.int8(),
            "utinyint": pa.uint8(),
            "smallint": pa.int16(),
            "usmallint": pa.uint16(),
            "ubigint": pa.uint64(),
            "float": pa.float64(),
            "double": pa.float64(),
            "number": pa.float64(),
            "float4": pa.float32(),
        }
        for name, arrow_type in expected_types.items():
            assert table.schema.field(name).type == arrow_type, name
        assert table.num_rows == 1

    def test_date_and_timestamp_types(self) -> None:
        columns = [
            _prim("strict_date", PrimitiveType.StrictDate),
            _prim("date", PrimitiveType.Date),
            _prim("datetime", PrimitiveType.DateTime),
            _prim("timestamp", PrimitiveType.Timestamp),
        ]
        rows = [[
            "2021-01-02",
            "2021-01-02T03:04:05",
            "2021-01-02T03:04:05",
            "2021-01-02T03:04:05",
        ]]
        table = _handle(columns, rows)
        assert table.schema.field("strict_date").type == pa.date32()
        assert table.schema.field("date").type == pa.timestamp("ns")
        assert table.schema.field("datetime").type == pa.timestamp("ns")
        assert table.schema.field("timestamp").type == pa.timestamp("ns")
        result = table.to_pydict()
        assert result["strict_date"] == [datetime.date(2021, 1, 2)]
        assert result["datetime"] == [datetime.datetime(2021, 1, 2, 3, 4, 5)]

    def test_nanosecond_precision_is_preserved(self) -> None:
        # The crux of the ns decision: sub-microsecond digits must survive. A parse path through
        # Python `datetime` (microsecond-only) would silently drop the last three digits.
        columns = [_prim("ts", PrimitiveType.Timestamp)]
        table = _handle(columns, [["2024-01-02T03:04:05.123456789"]])
        assert table.schema.field("ts").type == pa.timestamp("ns")
        expected_ns = pd.Timestamp("2024-01-02T03:04:05.123456789").value
        assert table.column("ts").cast(pa.int64())[0].as_py() == expected_ns

    def test_tz_aware_input_preserved_as_utc(self) -> None:
        # tz-aware input keeps its timezone, consistent with the pandas path (datetime64[ns, UTC]).
        columns = [_prim("ts", PrimitiveType.DateTime)]
        table = _handle(columns, [["2014-12-02T21:00:00.000000000+0000"]])
        assert table.schema.field("ts").type == pa.timestamp("ns", tz="UTC")
        assert table.column("ts")[0].as_py() == datetime.datetime(
            2014, 12, 2, 21, 0, 0, tzinfo=datetime.timezone.utc
        )

    def test_offsetless_input_stays_naive(self) -> None:
        columns = [_prim("ts", PrimitiveType.DateTime)]
        table = _handle(columns, [["2014-12-02T21:00:00"]])
        assert table.schema.field("ts").type == pa.timestamp("ns")
        assert table.column("ts")[0].as_py() == datetime.datetime(2014, 12, 2, 21, 0, 0)

    def test_nulls_map_to_arrow_nulls(self) -> None:
        columns = [
            _prim("i", PrimitiveType.Integer),
            _prim("s", PrimitiveType.String),
            _prim("d", PrimitiveType.StrictDate),
            _prim("t", PrimitiveType.DateTime),
        ]
        table = _handle(columns, [[1, "x", "2021-01-01", "2021-01-01T00:00:00"], [None, None, None, None]])
        assert table.to_pydict() == {
            "i": [1, None],
            "s": ["x", None],
            "d": [datetime.date(2021, 1, 1), None],
            "t": [datetime.datetime(2021, 1, 1, 0, 0, 0), None],
        }

    def test_empty_result_yields_typed_empty_table(self) -> None:
        columns = [_prim("a", PrimitiveType.Integer), _prim("b", PrimitiveType.String)]
        table = _handle(columns, [])
        assert table.num_rows == 0
        assert table.schema.names == ["a", "b"]
        assert table.schema.field("a").type == pa.int64()
        assert table.schema.field("b").type == pa.string()

    def test_batching_invariance(self) -> None:
        columns = [_prim("i", PrimitiveType.Integer), _prim("s", PrimitiveType.String)]
        rows: PyLegendList[PyLegendList[object]] = [[i, f"v{i}"] for i in range(10)]
        whole = _handle(columns, rows, ArrowReadConfig(rows_per_batch=16_384))
        batched = _handle(columns, rows, ArrowReadConfig(rows_per_batch=1))
        assert whole.equals(batched)


class TestToArrowTableResultHandlerSpecialCases:

    def test_decimal_default_string(self) -> None:
        columns = [_prim("amount", PrimitiveType.Decimal), _prim("n", PrimitiveType.Numeric)]
        table = _handle(columns, [["1.50", "2.25"], [None, None]], ArrowReadConfig(parse_float_as_decimal=True))
        assert table.schema.field("amount").type == pa.string()
        assert table.schema.field("n").type == pa.string()
        assert table.to_pydict() == {"amount": ["1.50", None], "n": ["2.25", None]}

    def test_decimal_as_decimal128_when_configured(self) -> None:
        columns = [_prim("amount", PrimitiveType.Decimal)]
        config = ArrowReadConfig(
            decimal_as_string=False,
            decimal_precision=10,
            decimal_scale=2,
            parse_float_as_decimal=True,
        )
        table = _handle(columns, [["1.50"], [None]], config)
        assert table.schema.field("amount").type == pa.decimal128(10, 2)
        assert table.column("amount").to_pylist() == [pytest.approx(1.50), None]

    def test_enum_default_string(self) -> None:
        columns = [EnumTdsColumn("kind", "MyEnum", ["A", "B"])]
        table = _handle(columns, [["A"], ["B"], [None]])
        assert table.schema.field("kind").type == pa.string()
        assert table.column("kind").to_pylist() == ["A", "B", None]

    def test_enum_as_dictionary_when_configured(self) -> None:
        columns = [EnumTdsColumn("kind", "MyEnum", ["A", "B"])]
        table = _handle(columns, [["A"], ["B"], ["A"]], ArrowReadConfig(enum_as_dictionary=True))
        assert table.schema.field("kind").type == pa.dictionary(pa.int32(), pa.string())
        assert table.column("kind").to_pylist() == ["A", "B", "A"]

    def test_latest_date_raises(self) -> None:
        columns = [_prim("ld", PrimitiveType.LatestDate)]
        with pytest.raises(RuntimeError, match="LatestDate"):
            _handle(columns, [["2021-01-01"]])
