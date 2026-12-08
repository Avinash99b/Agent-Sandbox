# openpyxl — `import openpyxl`

Read and write Excel `.xlsx`/`.xlsm` workbooks: cells, formulas, styles, images and streaming for large sheets.

| | |
|---|---|
| **Version** | 3.1.5 |
| **Import** | `import openpyxl` |
| **Needs** | Pillow (only for embedding images) |
| **Best for** | Reading **and** writing `.xlsx`; the default engine for `pandas.to_excel` |

## Quick start
```python
import openpyxl
wb = openpyxl.Workbook()
wb.active["A1"] = "hi"
wb.save("c.xlsx")
print(openpyxl.load_workbook("c.xlsx").active["A1"].value)   # hi
```
`hi`

## Common tasks
- **Append rows** — `ws.append(["k", "v"]); ws.append([1, 2])`
- **Styles** — `from openpyxl.styles import Font, PatternFill, Alignment`
  ```python
  ws["A1"].font = Font(bold=True, color="FF0000")
  ws["A1"].fill = PatternFill("solid", fgColor="FFFF00")
  ws["A1"].alignment = Alignment(horizontal="center")
  ```
- **Number format** — `ws["B2"].number_format = "0.00"` (e.g. `"yyyy-mm-dd"`, `"0.00%"`)
- **Formula** — `ws["A3"] = "=SUM(A1:A2)"`
- **Column width / freeze** — `ws.column_dimensions["A"].width = 20; ws.freeze_panes = "A2"`
- **Column helpers** — `from openpyxl.utils import get_column_letter, column_index_from_string`
- **Embed image** — `from openpyxl.drawing.image import Image as XLImage; ws.add_image(XLImage("pic.png"), "B2")`
- **Multiple sheets** — `wb.create_sheet("Data")`, `wb.sheetnames`

```python
import openpyxl
from openpyxl.styles import Font

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Report"
ws.append(["name", "n"])
ws.append(["a", 3])
ws["A1"].font = Font(bold=True)
ws["A3"] = "=SUM(B2:B2)"
ws.column_dimensions["A"].width = 18
wb.save("book.xlsx")

wb2 = openpyxl.load_workbook("book.xlsx")
print(wb2.sheetnames, wb2["Report"]["A3"].value)   # ['Report'] =SUM(B2:B2)
```

## Streaming big sheets (memory)
```python
# Read: iterate rows without loading the whole sheet
wb = openpyxl.load_workbook("big.xlsx", read_only=True)
ws = wb.active
for row in ws.iter_rows(values_only=True):
    process(row)          # each row is a tuple
wb.close()                # required to release the file

# Write: build a huge sheet with almost no memory
wb = openpyxl.Workbook(write_only=True)
ws = wb.create_sheet()
for i in range(200_000):
    ws.append([i, i * i])
wb.save("big.xlsx")       # flat RSS (~50 MB); file stays small
```
`read_only=True` streams rows; `write_only=True` keeps rows off-heap. Use them for sheets over ~tens of thousands of rows.

## Edge cases in this sandbox
- **Memory (RLIMIT_AS ≈ 388 MB).** A naive `load_workbook` of a large sheet can exhaust memory. Prefer `read_only=True` / `write_only=True` and keep peak RSS < ~350 MB.
- **No LibreOffice.** There is no binary to convert `.xlsx` → PDF or to recalculate formulas, so a `data_only=True` read returns cached values only (see pitfalls).
- **`.xls` is unsupported** — openpyxl raises on the old binary format. Use `xlrd` for `.xls`.
- **HOME=/workspace.** Write workbooks with relative paths or under `$AGENT_WORKSPACE`; never hardcode `/workspace`.
- No OpenBLAS issues for openpyxl alone; `pandas.to_excel(..., engine="openpyxl")` inherits pandas' numpy import, so it needs the `OPENBLAS_NUM_THREADS=1` thread pinning described in the box notes.

## Pitfalls
- `data_only=True` returns the **cached** value; if the file was never opened by Excel there is no cache and formulas read as `None`. The formula string needs `data_only=False` (the default).
- openpyxl does **not** compute formulas and does **not** recalculate on save.
- In `read_only` mode the worksheet is limited (no random cell writes) and you **must** call `wb.close()`.
- In `write_only` mode you must create sheets with `create_sheet()`, write in row order, and cannot re-read previous rows.
- Styles live on the cell object, so set style on the same cell you wrote (`ws["A1"].font = ...` after `ws["A1"] = "x"`).

## See also
- `xlsxwriter.md` — a faster write-only `.xlsx` writer with more charting
- `xlrd.md` — read legacy `.xls` files
- `python-docx.md` — Word `.docx`
- `odfpy.md` — ODF spreadsheets
