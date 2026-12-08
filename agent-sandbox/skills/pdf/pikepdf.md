# pikepdf — `import pikepdf`

Python bindings to the QPDF engine for repairing, optimising, encrypting and
rewriting PDF structure (it does **not** extract text).

| | |
|---|---|
| **Version** | 10.18.4 (bundles libqpdf 12.4.2) |
| **Import** | `import pikepdf` |
| **Needs** | — (ships its own libqpdf; system qpdf 12.2.0 also in PATH) |
| **Best for** | repair, linearise/compress, encrypt, restructure pages |

## Quick start
```python
import pikepdf
pdf = pikepdf.new(); pdf.add_blank_page(page_size=(200, 200)); pdf.save("c.pdf")
print(len(pikepdf.open("c.pdf").pages))      # 1
```
→ `1`

## Common tasks
- **Optimise / linearise** —
  `pikepdf.open("src.pdf").save("opt.pdf", linearize=True, compress_streams=True)`
- **Page count / media box** — `len(pdf.pages)`;
  `list(pdf.pages[0].mediabox)` → `[0, 0, 200, 200]`
- **Copy pages between files** —
```python
dst = pikepdf.new()
with pikepdf.open("src.pdf") as src:
    dst.pages.extend(src.pages)
dst.save("copied.pdf")
```
- **Metadata** — `pdf.docinfo["/Title"] = "T"` then save; read back
  `pdf.docinfo.get("/Title")` → `'T'`
- **Iterate pages** — `for page in pdf.pages: page.mediabox`
- **Encrypt** — `pdf.save("enc.pdf", encryption=pikepdf.Encryption(owner="owner", user="user"))`;
  reopen with `pikepdf.open("enc.pdf", password="user")`
- **Version** — `pikepdf.__version__` → `'10.18.4'`;
  engine `pikepdf.__libqpdf_version__` → `'12.4.2'`

## Edge cases in this sandbox
- `RLIMIT_AS` ≈ **388 MB** / **512 MB** cgroup / **0.2 vCPU**: pikepdf builds the
  whole PDF structure in memory, so avoid opening several large files at once.
- No text-extraction helper exists in the package (verified: no `extract_text`
  symbol). Use pdfplumber/PyMuPDF for text and pikepdf for structure.
- No numpy import → no OpenBLAS / thread-stack pinning needed.
- `RLIMIT_FSIZE` is **2 GiB** and max open files is **1024** — always close
  handles with `with pikepdf.open(...) as pdf:`.
- Write outputs to the workspace (`HOME=/workspace`); `/tmp` is a 64 MB tmpfs,
  too small for large intermediate PDFs.

## Pitfalls
- Opening a user-encrypted PDF without the password raises
  `pikepdf.PasswordError` — even reading `len(pdf.pages)` fails; pass
  `password=` to `pikepdf.open(...)`.
- `save()` is not in-place: you must give a target path (or write to bytes).

## See also
- `pypdf.md` — high-level merge/split in pure Python.
- `pymupdf.md` — text, images and rendering.
- `pdfplumber.md` — table extraction over the same files.
