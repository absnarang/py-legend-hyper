[![FINOS - Incubating](https://cdn.jsdelivr.net/gh/finos/contrib-toolbox@master/images/badge-incubating.svg)](https://community.finos.org/docs/governance/Software-Projects/stages/incubating)
[![pypi](https://img.shields.io/pypi/v/pylegend.svg)](https://pypi.org/project/pylegend/)
[![python](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)](https://www.python.org/downloads)
![CI Testing](https://img.shields.io/badge/CI%20Testing-Linux%20%7C%20%20Windows%20-orange)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
![Build](https://github.com/finos/pylegend/workflows/Build%20CI/badge.svg)
![CVE Scan](https://github.com/finos/pylegend/workflows/CVE%20Scan/badge.svg)
![License Scan](https://github.com/finos/pylegend/workflows/License%20Scan/badge.svg)
[![Codecov](https://codecov.io/gh/finos/pylegend/branch/main/graph/badge.svg)](https://app.codecov.io/gh/finos/pylegend)

# PyLegend

<b> -- Library is under active development -- </b>

> ### 🚀 py-legend-hyper
> A showcase fork of **[FINOS PyLegend](https://github.com/finos/pylegend)** built around one idea: making data flow *effortlessly* across the modern Python stack. Author queries in **LegendQL** or a **pandas**-style API, materialize them in-memory through **Apache Arrow**, and hand off between all three with zero friction.
>
> **Available now** — zero-copy-friendly Arrow output via `frame.to_arrow()`: nanosecond-precise and type-faithful ([details below](#serializing-results-to-apache-arrow)).
>
> **On the roadmap** (skunkworks) — an **[Ibis](https://ibis-project.org/)** backend, **Snowpark for Python** interop, and **text-to-PyLegend** (natural language → governed Legend queries).
>
> Built on, and with full credit to, **[FINOS PyLegend](https://github.com/finos/pylegend)** (Apache-2.0).

PyLegend is part of [Legend](https://github.com/finos/legend) data management platform suite. It is a python client library which enables easy and streamlined integration of python clients with Legend ecosystem, providing interactive query building and push-down execution capabilities.

## Serializing results to Apache Arrow

PyLegend can materialize any query result directly into an [Apache Arrow](https://arrow.apache.org/) `pyarrow.Table` via `frame.to_arrow()`, alongside the existing `frame.to_pandas()`. Because result serialization is API-agnostic, this works identically across all three query-building APIs — pandas-style, LegendQL, and legacy.

```python
from pylegend.extensions.tds.result_handler import ArrowReadConfig

# `frame` is any TDS frame built with the pandas, LegendQL, or legacy API
table = frame.to_arrow()                                              # -> pyarrow.Table

# optionally tune serialization
table = frame.to_arrow(arrow_read_config=ArrowReadConfig(rows_per_batch=50_000))
```

Highlights:

- **Width-accurate types** — Legend primitives map to their natural Arrow types (`Int`→`int32`, `UInt`→`uint32`, `BigInt`→`int64`, `Float4`→`float32`, `Boolean`→`bool`, …) rather than a lowest-common-denominator dtype.
- **Nanosecond-precision timestamps** — `DateTime`/`Timestamp` become `timestamp('ns')`, preserving sub-microsecond precision end to end for sources that emit nanosecond timestamps. Timezone handling matches the pandas path: tz-aware UTC when the source carries an offset, tz-naive otherwise.
- **Lossless decimals by default** — `Decimal`/`Numeric` serialize to `string()` to avoid silent precision loss; opt into `decimal128(precision, scale)` through `ArrowReadConfig`.
- **Streaming and batched** — rows are streamed and assembled into record batches (configurable `rows_per_batch`), mirroring the pandas serializer.
- **Enums** — preserved as `string()` by default, or `dictionary(int32, string)` via `ArrowReadConfig(enum_as_dictionary=True)`.

`pyarrow` is a core dependency, so `to_arrow()` works out of the box after `poetry install` — no extra install step.

## Build from source

PyLegend requires Python 3.9 or higher. We use [Poetry](https://python-poetry.org/) tool for dependency management and packaging. To install poetry, follow instructions [here](https://python-poetry.org/docs/#installation).

Run `poetry install` to install dependencies. If you intend to contribute, install dev dependencies using the command `poetry install --with dev`.

## Contributing
For any questions, bugs or feature requests please open an [issue](https://github.com/finos/pylegend/issues).

To submit a contribution:
1. Fork it (<https://github.com/finos/pylegend/fork>)
2. Create your feature branch (`git checkout -b feature/fooBar`)
3. Read our [contribution guidelines](./CONTRIBUTING.md) and [Community Code of Conduct](https://www.finos.org/code-of-conduct)
4. Commit your changes (`git commit -am 'Add some fooBar'`)
5. Push to the branch (`git push origin feature/fooBar`)
6. Create a new Pull Request

_NOTE:_ Commits and pull requests to FINOS repositories will only be accepted from those contributors with an active, executed Individual Contributor License Agreement (ICLA) with FINOS OR who are covered under an existing and active Corporate Contribution License Agreement (CCLA) executed with FINOS. Commits from individuals not covered under an ICLA or CCLA will be flagged and blocked by the FINOS Clabot tool (or [EasyCLA](https://community.finos.org/docs/governance/Software-Projects/easycla)). Please note that some CCLAs require individuals/employees to be explicitly named on the CCLA.

*Need an ICLA? Unsure if you are covered under an existing CCLA? Email [help@finos.org](mailto:help@finos.org)*

## License

Copyright 2023 Goldman Sachs

Distributed under the [Apache License, Version 2.0](http://www.apache.org/licenses/LICENSE-2.0).

SPDX-License-Identifier: [Apache-2.0](https://spdx.org/licenses/Apache-2.0)
