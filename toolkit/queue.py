"""Maintain the project's Obsidian paper checklist."""
from contextlib import contextmanager
import fcntl
import re
from tempfile import NamedTemporaryFile
from pathlib import Path
from uuid import uuid4

HEADER = """# Paper requests

Save the PDF in Zotero, then tick **Ready**. The agent looks for a readable PDF
on matching Zotero records and ticks **Answered** after addressing the question.
"""
SECTION = re.compile(r"(?m)^## Request ([a-f0-9]{8})\n")
FIELDS = ("Title", "Link", "Question", "DOI", "Zotero item")


def entries(text):
    sections = list(SECTION.finditer(text))
    for index, section in enumerate(sections):
        end = sections[index + 1].start() if index + 1 < len(sections) else len(text)
        block = text[section.end():end]
        entry = {label: field(block, label) for label in FIELDS}
        entry.update(id=section[1], ready=checked(block, "Ready"),
                     answered=checked(block, "Answered"), start=section.end(), end=end)
        yield entry


def field(block, label):
    match = re.search(rf"(?m)^- \*\*{label}\*\* ([^\n]*)$", block)
    return match[1].strip() if match else ""


def checked(block, label):
    return re.search(rf"(?mi)^- \[x\] {label}$", block) is not None


def read(path):
    return path.read_text() if path.exists() else HEADER


@contextmanager
def edit(path, lock_path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield read(path)


def replace(path, original, text):
    staged = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as stream:
            staged = Path(stream.name)
            stream.write(text)
        if read(path) != original:
            raise ValueError("The queue changed during editing. Retry to preserve the newer edit.")
        staged.replace(path)
    finally:
        if staged:
            staged.unlink(missing_ok=True)


def clean(text):
    return " ".join(text.split())


def add(path, original, title, link, question, doi, key):
    values = list(map(clean, [title, link, question, doi, key]))
    for entry in entries(original):
        same_source = (entry["Title"].casefold() == values[0].casefold()
                       or bool(key and key == entry["Zotero item"])
                       or bool(doi and doi.casefold() == entry["DOI"].casefold()))
        if not entry["answered"] and same_source and entry["Question"] == values[2]:
            return entry["id"], False
    request_id = uuid4().hex[:8]
    details = "\n".join(f"- **{label}** {value}" for label, value in zip(FIELDS, values))
    block = f"## Request {request_id}\n\n{details}\n- [ ] Ready\n- [ ] Answered\n"
    replace(path, original, f"{original.rstrip()}\n\n{block}")
    return request_id, True


def tick(path, original, entry, label):
    block = original[entry["start"]:entry["end"]]
    updated, count = re.subn(rf"(?m)^- \[ \] {label}$", f"- [x] {label}", block, count=1)
    if count:
        replace(path, original, original[:entry["start"]] + updated + original[entry["end"]:])
