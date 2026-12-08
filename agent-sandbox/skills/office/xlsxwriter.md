# xlsxwriter — `import xlsxwriter`

Fast **write-only** Excel `.xlsx` writer with rich formatting and native charts.

| | |
|---|---|
| **Version** | 3.3.5 |
| **Import** | `import xlsxwriter` |
| **Needs** | — |
| **Best for** | Generating big/pretty `.xlsx` from scratch (charts, formats, low memory) |

## Quick start
```python
import xlsxwriter
wb = xlsxwriter.Workbook("c2.xlsx", {"constant_memory": True})
ws = wb.add_worksheet()
fmt = wb.add_format({"bold": True})
ws.write(0, 0, "n", fmt)
ws.write(0, 1, 1.5)
wb.close()
```
Writes `c2.xlsx`; cell `B1` is `1.5`. **`wb.close()` is mandatory** and writes the file.

## Common tasks
- **Rows / columns** — `ws.write_row(0, 0, ["a", "b", "c"])`, `ws.write_column(0, 0, [1, 2, 3])`
- **Formulas** — `ws.write_formula(2, 1, "=SUM(B2:B2)")` (A1-style references in the string)
- **Dates** — `ws.write_datetime(3, 0, datetime.date(2026, 12, 8), wb.add_format({"num_format": "yyyy-mm-dd"}))`
- **Numeric/blank** — `ws.write_number(1, 1, 3)`, `ws.write_blank(1, 2, None)`
- **Column width** — `ws.set_column("A:A", 18)`
- **Merge** — `ws.merge_range("D1:E1", "merged")`
- **Charts** — `chart = wb.add_chart({"type": "column"}); chart.add_series({"values": "=Data!$B$2:$B$2"}); ws.insert_chart("A5", chart)`
- **Multiple sheets** — `wb.add_worksheet("Data")`

```python
import xlsxwriter, datetime

wb = xlsxwriter.Workbook("report.xlsx")
ws = wb.add_worksheet("Data")

bold = wb.add_format({"bold": True})
ws.write_row(0, 0, ["name", "n"], bold)
ws.merge_range("D1:E1", "merged")
ws.write(1, 0, "a"); ws.write(1, 1, 3)
ws.write_formula(2, 1, "=SUM(B2:B2)")
date_fmt = wb.add_format({"num_format": "yyyy-mm-dd"})
ws.write_datetime(3, 0, datetime.date(2026, 12, 8), date_fmt)
ws.set_column("A:A", 18)

chart = wb.add_chart({"type": "column"})
chart.add_series({"values": "=Data!$B$2:$B$2"})
ws.insert_chart("A5", chart)
wb.close()
```

## Memory: `constant_memory`
```python
wb = xlsxwriter.Workbook("big.xlsx", {"constant_memory": True})
ws = wb.add_worksheet()
for r in range(100_000):
    ws.write_row(r, 0, [r, r * r])   # write strictly top-to-bottom
wb.close()
```
With `constant_memory` XlsxWriter flushes each row to disk and keeps only the current row in memory — 100k rows stay flat (~1 MB growth, ~50 MB RSS in the box). Without it, all rows are held until `close()`.

## Edge cases in this sandbox
- **Write-only.** XlsxWriter cannot open or read an existing `.xlsx`; read with `openpyxl` instead.
- **`constant_memory` requires increasing row order.** Once you advance past a row it is flushed, so writing/merging/charting an *earlier* row afterwards is silently dropped. Write top-to-bottom (e.g. do `merge_range` on row 0 before writing later rows).
- **Memory (RLIMIT_AS ≈ 388 MB).** For large output always pass `{"constant_memory": True}`; peak RSS otherwise scales with row count.
- **No LibreOffice.** No `.xlsx` → PDF conversion and no formula recalculation — formulas are written as strings, evaluated only when Excel/Sheets opens the file.
- **HOME=/workspace.** Write with relative paths or under `$AGENT_WORKSPACE`; never hardcode `/workspace`. Output goes in the workspace, then publish with `present_file`.

## Pitfalls
- Forgetting `wb.close()` leaves a corrupt/empty file — always close, ideally in a `try/finally`.
- `write()` is polymorphic (guesses type); use `write_string`/`write_number` when you need certainty.
- Formatting is done with `add_format({...})` objects; pass them as the extra argument to `write*`/`write_row`.
- Dates must use `write_datetime` **with** a `num_format`; otherwise the serial number shows as a plain number.
- Charts reference sheets by name (e.g. `=Data!$B$2:$B$2`); a wrong/renamed sheet name yields an empty chart.
- `constant_memory` disables some features that need random access to earlier rows.

## See also
- `openpyxl.md` — the read/write `.xlsx` library (use it to read these files back)
- `xlrd.md` — read legacy `.xls`
- `python-docx.md` — Word `.docx`
