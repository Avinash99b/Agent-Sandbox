# PyYAML — `import yaml`

Load and dump YAML: config files, front matter, and human-friendly data
interchange.

| | |
|---|---|
| **Version** | 6.0.4 |
| **Import** | `import yaml` |
| **Needs** | — (pure Python; the optional libyaml C bindings are unused here) |
| **Best for** | readable config/data with safe, round-trippable loads |

## Quick start
```python
import yaml
print(yaml.safe_load(yaml.safe_dump({"a": [1, 2]})))   # {'a': [1, 2]}
```

## Common tasks
- **Use `safe_load` / `safe_dump` for untrusted data**:
```python
yaml.safe_dump({"a": [1, 2]})           # 'a:\n- 1\n- 2\n'
yaml.safe_load("a: 1\nb: [2, 3]")       # {'a': 1, 'b': [2, 3]}
```
- **`load()` now REQUIRES a `Loader`** — the PyYAML 6 breaking change:
```python
yaml.load("a: 1")
# TypeError: load() missing 1 required positional argument: 'Loader'
yaml.load("a: 1", Loader=yaml.FullLoader)     # {'a': 1}
yaml.load("a: 1", Loader=yaml.SafeLoader)     # {'a': 1}  (preferred)
```
- **`!!python/object` tags are unsafe** — only `unsafe_load` runs the constructor:
```python
class P: pass
yaml.dump(P())                 # '!!python/object:__main__.P {}\n'
yaml.safe_load(s)              # ConstructorError: could not determine a constructor…
yaml.full_load(s)              # ConstructorError (blocks custom classes)
yaml.unsafe_load(s)            # returns a P instance ← executes code, avoid
```
- **Loaders** — `SafeLoader` (plain data), `FullLoader` (a safer subset of Python
  tags), `UnsafeLoader` / `Loader` (arbitrary objects). Prefer `SafeLoader`.
- **Multiple documents** — `yaml.safe_load_all(stream)` /
  `yaml.safe_dump_all([...])`.
- **Keep key order** — `yaml.safe_dump(data, sort_keys=False)`.
- **Anchors / aliases / merge keys** work out of the box on load.

## Edge cases in this sandbox
- Pure Python, negligible memory — safe under the 388 MB `RLIMIT_AS` cap; no
  threads and no system binary or network needed.
- YAML is UTF-8; the box sets `LANG=C.UTF-8`. Open files with
  `encoding="utf-8"` on both read and write.
- Write dumped config/output under the workspace; `/` is read-only except the
  workspace and the 64 MB `/tmp`.

## Pitfalls
- Bare `yaml.load(...)` **raises `TypeError`** in PyYAML 6 — and even with a
  `Loader` it is dangerous on untrusted input. Use `safe_load`.
- There is **no `yaml.unsafe_dump`**; to serialise arbitrary objects use
  `yaml.dump(obj)` (unsafe output), but prefer converting to plain types first.
- `safe_dump` cannot represent arbitrary objects →
  `RepresenterError: ('cannot represent an object', <…>)`. Convert to
  dict/list/str first.
- YAML is a JSON superset but with surprises: `yes`/`no` → `True`/`False`,
  `1.0` → float, `on`/`off` are booleans (the "Norway problem": `NO` → `False`).

## See also
- `markdown.md` — YAML is common as Markdown front matter (the `meta` extension).
- `tabulate.md` — render loaded records as a table.
- `beautifulsoup4.md` — scrape data, then serialise the result as YAML.
