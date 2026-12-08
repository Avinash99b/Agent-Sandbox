# xlrd — `import xlrd`

Read **legacy Excel `.xls`** files (BIFF, Excel 97-2003). xlrd 2.x deliberately reads *only* `.xls`.

| | |
|---|---|
| **Version** | 2.0.2 |
| **Import** | `import xlrd` |
| **Needs** | — |
| **Best for** | Reading old binary `.xls` workbooks |

## Quick start
```python
import xlrd
book = xlrd.open_workbook("legacy.xls")       # .xls only — NOT .xlsx
sheet = book.sheet_by_index(0)
print(book.nsheets, book.sheet_names())       # 1 ['S1']
print(sheet.nrows, sheet.ncols)               # 2 2
print(sheet.row_values(0))                    # ['name', 'n']
print(sheet.cell_value(1, 0), sheet.cell_value(1, 1))   # a 3.5
```
`1 ['S1']` / `2 2` / `['name', 'n']` / `a 3.5`

## Common tasks
- **By index / name** — `book.sheet_by_index(0)`, `book.sheet_by_name("S1")`, `sheet.name`
- **Dimensions** — `sheet.nrows`, `sheet.ncols`
- **Whole rows / columns** — `sheet.row_values(0)`, `sheet.col_values(0)`
- **One cell** — `sheet.cell_value(r, c)` (typed value), `sheet.cell_type(r, c)`, `sheet.cell(r, c)`
- **Excel dates** — `xlrd.xldate_as_datetime(sheet.cell_value(r, c), book.datemode)`
- **From bytes in memory** — `xlrd.open_workbook(file_contents=data)`
- **Cell type constants** — `xlrd.XL_CELL_TEXT` (1), `XL_CELL_NUMBER` (2), `XL_CELL_DATE` (3), `XL_CELL_BOOLEAN` (4), `XL_CELL_ERROR` (5), `XL_CELL_EMPTY` (0)

```python
import xlrd, datetime

book = xlrd.open_workbook("data.xls")
sheet = book.sheet_by_name("S1")

for r in range(sheet.nrows):
    row = sheet.row_values(r)
    if any(sheet.cell_type(r, c) == xlrd.XL_CELL_DATE for c in range(sheet.ncols)):
        row = [xlrd.xldate_as_datetime(v, book.datemode)
               if sheet.cell_type(r, i) == xlrd.XL_CELL_DATE else v
               for i, v in enumerate(row)]
    print(row)
```
```python
# memory-friendlier for very large workbooks
book = xlrd.open_workbook("big.xls", on_demand=True)
sheet = book.sheet_by_index(0)
print(sheet.nrows, book.sheet_names())
book.release_resources()
```

## Edge cases in this sandbox
- **xlrd cannot read `.xlsx`.** `xlrd.open_workbook("file.xlsx")` raises
  `XLRDError: Excel xlsx file; not supported`. Use `openpyxl` for `.xlsx`/`.xlsm`.
- **No `.xls` writer installed.** `xlwt` is not preinstalled, so you cannot *create* a `.xls` in the box without `pip install --user xlwt` (network is slow). Write `.xlsx` with `openpyxl`/`xlsxwriter` instead; prefer that unless a legacy `.xls` is genuinely required.
- **Memory (RLIMIT_AS ≈ 388 MB).** Loaded sheets live in RAM; use `on_demand=True` to fetch sheets lazily and `release_resources()` when done, and avoid `formatting_info=True` on big files.
- **No LibreOffice.** xlrd reads only; there is no converter to turn `.xls` into PDF/`.xlsx`.
- **HOME=/workspace.** Inputs and outputs use relative paths or `$AGENT_WORKSPACE`; never hardcode `/workspace`.

## Pitfalls
- xlrd 2.x removed `.xlsx` support on purpose — do not reach for it on modern files.
- Dates are stored as serial numbers; you must call `xldate_as_datetime(value, book.datemode)` and use the workbook's own `datemode` (0 = 1900 epoch, 1 = 1904).
- With the default `ragged_rows=False`, short rows are padded to `ncols` with empty cells; cells can have type `XL_CELL_EMPTY`.
- `formatting_info=True` is much slower and heavier — only request it when you need cell formats.
- `.xls` from other tools can be truncated/corrupt; pass `ignore_workbook_corruption=True` only as a last resort.

## See also
- `openpyxl.md` — read/write modern `.xlsx` (the usual replacement)
- `xlsxwriter.md` — fast `.xlsx` writer
- `python-docx.md` — Word `.docx`
