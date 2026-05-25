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

# `pyarrow` is a core dependency (like `pandas`). `pandas` is used to parse temporal values into
# int64-nanosecond `datetime64[ns]` before handing them to Arrow zero-copy (see _build_array),
# which preserves nanosecond precision a Python `datetime` round-trip would truncate.

import ijson  # type: ignore
import pandas as pd
import pyarrow as pa  # type: ignore
from decimal import Decimal as PythonDecimal
from pylegend._typing import (
    PyLegendSequence,
    TYPE_CHECKING
)
if TYPE_CHECKING:
    from pylegend.core.tds.tds_frame import PyLegendTdsFrame  # pragma: no cover
from pylegend.core.tds.tds_column import TdsColumn, PrimitiveTdsColumn, EnumTdsColumn
from pylegend.core.tds.result_handler.result_handler import ResultHandler
from pylegend.core.request.response_reader import ResponseReader

__all__: PyLegendSequence[str] = [
    "ToArrowTableResultHandler",
    "ArrowReadConfig"
]

# StrictDate -> date32(); DateTime/Timestamp/Date -> timestamp('ns').
DATE32_TYPES = ["StrictDate"]
TIMESTAMP_TYPES = ["DateTime", "Timestamp", "Date"]
DECIMAL_TYPES = ["Decimal", "Numeric"]

# Clean PrimitiveType -> pa.DataType mappings (cross-checked against COLUMN_TYPE_DTYPE_MAP).
COLUMN_TYPE_ARROW_MAP = {
    "Boolean": pa.bool_(),
    "String": pa.string(),
    "Varchar": pa.string(),
    "Integer": pa.int64(),
    "BigInt": pa.int64(),
    "Int": pa.int32(),
    "UInt": pa.uint32(),
    "TinyInt": pa.int8(),
    "UTinyInt": pa.uint8(),
    "SmallInt": pa.int16(),
    "USmallInt": pa.uint16(),
    "UBigInt": pa.uint64(),
    "Float": pa.float64(),
    "Double": pa.float64(),
    "Number": pa.float64(),
    "Float4": pa.float32(),
}


class ArrowReadConfig:
    __rows_per_batch: int
    __decimal_as_string: bool
    __enum_as_dictionary: bool
    __decimal_precision: int
    __decimal_scale: int
    __parse_float_as_decimal: bool

    def __init__(
            self,
            rows_per_batch: int = 16_384,
            decimal_as_string: bool = True,
            enum_as_dictionary: bool = False,
            decimal_precision: int = 38,
            decimal_scale: int = 9,
            parse_float_as_decimal: bool = False,
    ) -> None:
        self.__rows_per_batch = rows_per_batch
        self.__decimal_as_string = decimal_as_string
        self.__enum_as_dictionary = enum_as_dictionary
        self.__decimal_precision = decimal_precision
        self.__decimal_scale = decimal_scale
        self.__parse_float_as_decimal = parse_float_as_decimal

    def rows_per_batch(self) -> int:
        return self.__rows_per_batch

    def decimal_as_string(self) -> bool:
        return self.__decimal_as_string

    def enum_as_dictionary(self) -> bool:
        return self.__enum_as_dictionary

    def decimal_precision(self) -> int:
        return self.__decimal_precision

    def decimal_scale(self) -> int:
        return self.__decimal_scale

    def parse_float_as_decimal(self) -> bool:
        return self.__parse_float_as_decimal


class ToArrowTableResultHandler(ResultHandler["pa.Table"]):
    __arrow_read_config: ArrowReadConfig

    def __init__(
            self,
            arrow_read_config: ArrowReadConfig = ArrowReadConfig()
    ) -> None:
        self.__arrow_read_config = arrow_read_config

    def handle_result(self, frame: "PyLegendTdsFrame", result: ResponseReader) -> "pa.Table":
        schema = ToArrowTableResultHandler._build_schema(frame, self.__arrow_read_config)
        batches = list(
            self._read_partial_batches(  # type: ignore
                frame,
                schema,
                ijson.items(
                    result,
                    "result.rows.item.values",
                    use_float=not self.__arrow_read_config.parse_float_as_decimal()
                ),
            )
        )
        if not batches:
            return schema.empty_table()
        # Schema is inferred from the batches (not the static schema) so temporal columns carry the
        # timezone the data implies - matching the pandas path, which keeps `pd.to_datetime`'s tz.
        return pa.Table.from_batches(batches)

    def _read_partial_batches(self, frame, schema, row_iter):  # type: ignore
        all_values_list = []
        cnt = 0
        for row in row_iter:
            all_values_list.extend(row)
            cnt += 1
            if cnt == self.__arrow_read_config.rows_per_batch():
                yield self._create_batch_from_list(all_values_list, frame, schema)  # type: ignore
                all_values_list = []
                cnt = 0

        if cnt > 0:
            yield self._create_batch_from_list(all_values_list, frame, schema)  # type: ignore
            all_values_list = []
            cnt = 0

        if cnt == 0 and len(all_values_list) == 0:
            return
        else:
            raise RuntimeError("Unexpected state")  # pragma: no cover

    def _create_batch_from_list(self, all_values_list, frame, schema):  # type: ignore
        columns = frame.columns()
        columns_length = len(columns)
        arrays = [
            self._build_array(all_values_list[i::columns_length], x, schema.field(i).type)  # type: ignore
            for (i, x) in enumerate(columns)
        ]
        # Build from arrays/names rather than the static schema: temporal arrays may carry a tz the
        # static schema can't know up front. Non-temporal arrays are built with an explicit type, so
        # the inferred batch schema is still stable across batches.
        return pa.RecordBatch.from_arrays(arrays, names=[c.get_name() for c in columns])

    def _build_array(self, column_data, column, arrow_type):  # type: ignore
        config = self.__arrow_read_config

        if isinstance(column, EnumTdsColumn):
            arr = pa.array([None if v is None else str(v) for v in column_data], type=pa.string())
            return arr.dictionary_encode() if config.enum_as_dictionary() else arr

        col_type = column.get_type()

        if col_type in DECIMAL_TYPES:
            if config.decimal_as_string():
                return pa.array([None if v is None else str(v) for v in column_data], type=pa.string())
            return pa.array(
                [None if v is None else PythonDecimal(str(v)) for v in column_data],
                type=arrow_type
            )

        if col_type in DATE32_TYPES:
            # StrictDate carries no time/tz; cast the ns timestamp down to a pure calendar date.
            series = ToArrowTableResultHandler._to_datetime_series(column_data)  # type: ignore
            return pa.Array.from_pandas(series, type=pa.timestamp("ns")).cast(pa.date32())

        if col_type in TIMESTAMP_TYPES:
            # Preserve whatever timezone the ISO-8601 string implies, exactly as the pandas path does
            # (tz-aware `+0000` data -> timestamp('ns', tz='UTC'); offsetless data -> tz-naive). Do NOT
            # pass an explicit type here, or pyarrow would force tz-naive and diverge from pandas.
            series = ToArrowTableResultHandler._to_datetime_series(column_data)  # type: ignore
            return pa.Array.from_pandas(series)

        return pa.array(column_data, type=arrow_type)

    @staticmethod
    def _to_datetime_series(column_data):  # type: ignore
        # Parse via pandas (a core dep) so ISO-8601 strings go straight to int64-ns datetime64[ns],
        # preserving nanoseconds. A path through Python `datetime` would truncate to microseconds.
        return pd.to_datetime(pd.Series(column_data, dtype="object"), format="ISO8601")

    @staticmethod
    def _build_schema(frame: "PyLegendTdsFrame", config: ArrowReadConfig) -> "pa.Schema":
        return pa.schema([
            pa.field(c.get_name(), ToArrowTableResultHandler._arrow_type_for_column(c, config), nullable=True)
            for c in frame.columns()
        ])

    @staticmethod
    def _arrow_type_for_column(column: TdsColumn, config: ArrowReadConfig) -> "pa.DataType":
        if isinstance(column, EnumTdsColumn):
            return pa.dictionary(pa.int32(), pa.string()) if config.enum_as_dictionary() else pa.string()

        if not isinstance(column, PrimitiveTdsColumn):
            raise RuntimeError(  # pragma: no cover
                f"Cannot infer Arrow type for column '{column.get_name()}' "
                f"with type '{column.get_type()}'"
            )

        col_type = column.get_type()
        if col_type in COLUMN_TYPE_ARROW_MAP:
            return COLUMN_TYPE_ARROW_MAP[col_type]
        if col_type in DECIMAL_TYPES:
            if config.decimal_as_string():
                return pa.string()
            return pa.decimal128(config.decimal_precision(), config.decimal_scale())
        if col_type in DATE32_TYPES:
            return pa.date32()
        if col_type in TIMESTAMP_TYPES:
            # Used for the static schema (empty result + non-temporal lookups). For non-empty results
            # the real type is inferred from the data and may be tz-aware (see _build_array).
            return pa.timestamp("ns")
        if col_type == "LatestDate":
            raise RuntimeError(
                f"Cannot serialize column '{column.get_name()}' with type 'LatestDate' to Arrow. "
                f"LatestDate is a pure-language sentinel and has no Arrow representation."
            )
        raise RuntimeError(  # pragma: no cover
            f"Cannot infer Arrow type for column '{column.get_name()}' with type '{col_type}'"
        )
