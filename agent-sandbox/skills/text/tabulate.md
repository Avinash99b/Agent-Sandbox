# tabulate — `import tabulate`

Pretty-print tabular data to plain text, GitHub Markdown, HTML, LaTeX and more.

| | |
|---|---|
| **Version** | 0.10.0 |
| **Import** | `import tabulate` |
| **Needs** | — (pure Python); **required by `pandas.DataFrame.to_markdown()`** |
| **Best for** | quick tables in terminals, READMEs and reports |

## Quick start
```python
import tabulate
print(tabulate.tabulate([["a", 1]], headers=["k", "v"], tablefmt="github"))
```
→
```
| k   |   v |
|-----|-----|
| a   |   1 |
```

## Common tasks
- **Formats** (`tablefmt=`) — `github`, `pipe`, `grid`, `simple`, `html`,
  `latex`, `fancy_grid`, plus `psql`, `rst`, `tsv`, … Alignment is automatic:
```python
tabulate.tabulate(rows, headers=["k", "v"], tablefmt="grid")
```
- **List of dicts** — use `headers="keys"` so dict keys become the header:
```python
d = [{"k": "a", "v": 1}, {"k": "b", "v": 2}]
tabulate.tabulate(d, headers="keys", tablefmt="github")
```
- **Number formatting / alignment** — `floatfmt=".2f"`,
  `colalign=("left", "right")`, `disable_numparse=True`.
- **`tablefmt="github"`** produces GitHub-flavoured Markdown that renders in
  READMEs and issues.
- **pandas bridge** — `DataFrame.to_markdown()` **needs tabulate installed** (it is),
  and defaults to the `pipe` format:
```python
import pandas as pd
pd.DataFrame({"k": ["a"], "v": [1]}).to_markdown()
# '|    | k   |   v |\n|---:|:----|----:|\n|  0 | a   |   1 |'
pd.DataFrame({"k": ["a"], "v": [1]}).to_markdown(tablefmt="grid")
# accepts any tabulate format
```

## Formats at a glance
- `github` / `pipe` — Markdown (GitHub styles `github` best).
- `grid` / `fancy_grid` — boxed, human-readable terminals.
- `simple` / `psql` / `rst` / `tsv` — lightweight plain output.
- `html` / `latex` — embed in web pages or TeX.

## Edge cases in this sandbox
- Pure Python, no threads, no system binary — safe under the 388 MB `RLIMIT_AS`
  cap; no `OPENBLAS_NUM_THREADS` pin needed for tabulate alone.
- The pandas snippet **does** import numpy → export
  `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1` before Python
  (otherwise `import numpy` aborts). See `../data/pandas.md`.
- If tabulate is ever removed, `to_markdown()` raises
  `ImportError: Missing optional dependency 'tabulate'` — do not uninstall it.
- Write generated `.md` / `.txt` output under the workspace; `/` is read-only.

## Pitfalls
- Wide tables are **not** wrapped — they overflow the 80-column `TERM=dumb`
  terminal; pick a compact `tablefmt` or trim columns first.
- `headers=` semantics differ: `"keys"` uses dict keys, `"firstrow"` consumes the
  first data row, and `"firstcol"` treats the first column as headers.
- `github` and `pipe` are both Markdown, but `pandas.to_markdown()` defaults to
  `pipe` (note the `:` alignment markers); pass `tablefmt="github"` for the plain
  style.
- Very large tables build the whole string in memory; chunk them if needed.

## See also
- `markdown.md` — feed these GitHub tables into the `tables` extension.
- `PyYAML.md` — load records, then tabulate them.
- `beautifulsoup4.md` — embed `tablefmt="html"` output and parse it back.
