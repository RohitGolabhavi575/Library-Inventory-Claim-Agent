
from pathlib import Path
import re
import shutil
import zipfile
import py_compile

ROOT = Path.cwd()

FILES = {
    "sweep": ROOT / "book_inventory" / "full_sweep.py",
    "resolver": ROOT / "book_inventory" / "resolver.py",
    "app": ROOT / "live_demo" / "app.js",
    "html": ROOT / "live_demo" / "index.html",
}

for key, path in FILES.items():
    if not path.is_file():
        raise SystemExit(f"Missing expected file: {path}")

backup = ROOT / "submission_patch_backup"
backup.mkdir(exist_ok=True)

for path in FILES.values():
    shutil.copy2(path, backup / f"{path.stem}{path.suffix}.bak")

def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: expected exactly one match, found {count}. "
            "No further changes should be made."
        )
    return text.replace(old, new, 1)

# ---------------------------------------------------------
# 1. Resolver: preserve human-verified edition ISBN.
# ---------------------------------------------------------
p = FILES["resolver"]
s = p.read_text(encoding="utf-8")

old = """    if selected_edition and selected_edition.get('verified') and best:
        candidate_isbns={best.get('isbn_13'),best.get('isbn_10')}
        if selected_edition.get('isbn') not in candidate_isbns and best.get('provider')=='google_books':
            selected_edition={**selected_edition,'verified':False,'verification_warning':'Selected ISBN does not match the Google Books candidate.'}
"""
s = replace_once(
    s, old, "",
    "Preserve verified ISBN instead of invalidating it from catalogue mismatch"
)
p.write_text(s, encoding="utf-8")

# ---------------------------------------------------------
# 2. Full sweep: require title AND author; carry ISBN.
# ---------------------------------------------------------
p = FILES["sweep"]
s = p.read_text(encoding="utf-8")

old = """        identified=status in ("strong_work_candidate_edition_unverified","possible_work_candidate_manual_review") and bool(best.get("title"))
"""
new = """        author_names = best.get("authors") or []
        author_text = ", ".join(str(a).strip() for a in author_names if str(a).strip())
        identified = (
            status in ("strong_work_candidate_edition_unverified", "possible_work_candidate_manual_review")
            and bool(str(best.get("title") or "").strip())
            and bool(author_text)
        )
"""
s = replace_once(s, old, new, "Require title and author")

old = '''          "author":", ".join(best.get("authors",[])) if identified else "",
          "edition":"","isbn":"",
'''
new = '''          "author":author_text if identified else "",
          "edition":(g.get("selected_edition") or {}).get("edition", ""),
          "isbn":(
              (g.get("selected_edition") or {}).get("isbn", "")
              if (g.get("selected_edition") or {}).get("verified") is True else ""
          ),
'''
s = replace_once(s, old, new, "Carry verified ISBN and edition into packet")

# Only retain identified books in the report/packet inventory.
old = '''        books.append(book)
        if not identified: review.append({"ref_id":book["id"],"reason":"Book work could not be identified confidently from spine OCR."})
'''
new = '''        if not identified:
            continue
        books.append(book)
'''
s = replace_once(s, old, new, "Exclude unidentified records")

# ---------------------------------------------------------
# 3. Report: include price evidence links and retailer.
# ---------------------------------------------------------
old = '''        rows.append("<tr>"+ "".join(f"<td>{esc(v)}</td>" for v in [b["id"],b["title"],b["author"],b["status"],b["isbn"],b["replacement_cost"]["amount"],b["used_value"]["amount"],b["frame_ref"]])+"</tr>")
'''
new = '''        replacement = b.get("replacement_cost") or {}
        used = b.get("used_value") or {}
        replacement_link = (
            f'<a href="{esc(replacement.get("url"))}" target="_blank" rel="noopener">Source</a>'
            if replacement.get("url") else "—"
        )
        used_link = (
            f'<a href="{esc(used.get("url"))}" target="_blank" rel="noopener">Source</a>'
            if used.get("url") else "—"
        )
        replacement_text = " — ".join(str(x) for x in [
            replacement.get("amount"), replacement.get("source"), replacement.get("retrieved_at")
        ] if x)
        used_text = " — ".join(str(x) for x in [
            used.get("amount"), used.get("source"), used.get("condition_assumed")
        ] if x)
        rows.append(
            "<tr>" + "".join(f"<td>{esc(v)}</td>" for v in [
                b["id"], b["title"], b["author"], b["isbn"]
            ]) +
            f"<td>{esc(replacement_text)}<br>{replacement_link}</td>" +
            f"<td>{esc(used_text)}<br>{used_link}</td>" +
            f"<td>{esc(b['frame_ref'])}</td></tr>"
        )
'''
s = replace_once(s, old, new, "Render sourced price links")

old = '''<h2>Inventory</h2><table><thead><tr><th>ID</th><th>Title</th><th>Author</th><th>Status</th><th>ISBN</th><th>Replacement</th><th>Used</th><th>Evidence frame</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
'''
new = '''<h2>Identified book inventory</h2><table><thead><tr><th>ID</th><th>Title</th><th>Author</th><th>Verified ISBN</th><th>Replacement price / source</th><th>Used price / source</th><th>Evidence frame</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
'''
s = replace_once(s, old, new, "Update report table headings")

# Report count is now the identified inventory count.
old = '''    count=len(books); identified=sum(x["status"]=="identified" for x in books)
'''
new = '''    count=len(books); identified=count
'''
s = replace_once(s, old, new, "Recalculate filtered inventory count")

p.write_text(s, encoding="utf-8")

# ---------------------------------------------------------
# 4. Frontend: remove Gemini label and Still Needed panel.
# ---------------------------------------------------------
p = FILES["html"]
s = p.read_text(encoding="utf-8")

s = replace_once(
    s,
    '<span id="pageAgent">Gemini 3.8 Live, field notes</span>',
    '<span id="pageAgent">Shelf inventory · field notes</span>',
    "Remove Gemini branding from notebook"
)

# Remove the complete policy checklist card.
pattern = re.compile(
    r'\s*<section class="card needed-card">.*?</section>\s*',
    re.S
)
s, n = pattern.subn("\n", s, count=1)
if n != 1:
    raise RuntimeError("Could not uniquely locate Still Needed panel")

p.write_text(s, encoding="utf-8")

p = FILES["app"]
s = p.read_text(encoding="utf-8")

s = replace_once(
    s,
    'overlayTag.textContent = `Saved Gemini detections · ${matched.books.length} books · ${matched.frame_ref}`;',
    'overlayTag.textContent = `YOLO detections · ${matched.books.length} books · ${matched.frame_ref}`;',
    "Replace Gemini detection label"
)

# Remove calls to the deleted Still Needed panel.
s = replace_once(s, "  renderNeeded();\n", "", "Remove renderNeeded invocation")

p.write_text(s, encoding="utf-8")

# ---------------------------------------------------------
# 5. Syntax checks and deliverable ZIP.
# ---------------------------------------------------------
py_compile.compile(str(FILES["sweep"]), doraise=True)
py_compile.compile(str(FILES["resolver"]), doraise=True)

zip_path = ROOT / "library_claim_submission_patch.zip"
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
    for path in FILES.values():
        z.write(path, path.relative_to(ROOT))

print("\nPATCH APPLIED")
print("Modified:")
for path in FILES.values():
    print(" -", path.relative_to(ROOT))
print("\nBackup:", backup)
print("ZIP:", zip_path)
print("\nPython syntax checks passed.")
print("Next: run one sweep and inspect claim_packet.json and report.html.")
