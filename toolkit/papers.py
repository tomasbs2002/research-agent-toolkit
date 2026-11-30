"""Read Zotero metadata and index original PDF passages."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unicodedata

KEY = re.compile(r"[A-Z0-9]{8}\Z")
STOP = set("a an and are as at be by did do does for from had has how in into is it of on or that the their these they this to was were what when which who with would".split())


@dataclass
class Item:
    key: str
    title: str
    abstract: str = ""
    doi: str = ""
    url: str = ""

    @property
    def link(self):
        return f"zotero://select/library/items/{self.key}"


def signature(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def zotero_snapshot(root):
    # Copy the DB and WAL to private storage so SQLite never creates files in Zotero.
    database = root / "zotero.sqlite"
    files = [database, root / "zotero.sqlite-wal"]
    with tempfile.TemporaryDirectory(prefix="zotero-read-") as directory:
        for _ in range(3):
            before = [signature(path) for path in files]
            if not before[0]:
                raise ValueError(f"Zotero database missing at {database}")
            try:
                for source, stamp in zip(files, before):
                    target = Path(directory) / source.name
                    if stamp:
                        shutil.copyfile(source, target)
                    else:
                        target.unlink(missing_ok=True)
            except FileNotFoundError:
                continue
            if before == [signature(path) for path in files]:
                with closing(sqlite3.connect(Path(directory) / database.name)) as connection:
                    connection.execute("PRAGMA query_only=ON")
                    yield connection
                return
        raise ValueError("Zotero was updating during the snapshot. Retry when the update finishes.")


def catalog(db):
    items = {}
    for key, field, value in db.execute("""
        SELECT i.key, f.fieldName, v.value FROM items i
        JOIN libraries l USING (libraryID)
        JOIN itemData d USING (itemID) JOIN fields f USING (fieldID)
        JOIN itemDataValues v USING (valueID)
        WHERE l.type='user' AND f.fieldName IN ('title','abstractNote','DOI','url')
        AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
        AND i.itemID NOT IN (SELECT itemID FROM itemAttachments)
    """):
        item = items.setdefault(key, Item(key, ""))
        setattr(item, {"abstractNote": "abstract", "DOI": "doi"}.get(field, field), value or "")
    return items


def attachments(db, root, key, linked_base=None):
    for attachment, location in db.execute("""
        SELECT a.key, ia.path FROM itemAttachments ia
        JOIN items a ON a.itemID=ia.itemID JOIN items p ON p.itemID=ia.parentItemID
        JOIN libraries l ON p.libraryID=l.libraryID
        WHERE l.type='user' AND p.key=? AND ia.contentType='application/pdf'
        AND a.itemID NOT IN (SELECT itemID FROM deletedItems)
        ORDER BY a.key
    """, (key,)):
        if not location:
            yield attachment, None
        elif location.startswith("storage:"):
            yield attachment, root / "storage" / attachment / Path(location[8:]).name
        elif location.startswith("attachments:"):
            yield attachment, linked_base / location[12:] if linked_base else None
        else:
            path = Path(location)
            yield attachment, path if path.is_absolute() else None


def extract(path):
    if path is None or not path.is_file():
        raise ValueError("PDF file is unavailable locally")
    result = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", "-layout", str(path), "-"],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "PDF extraction failed")
    pages = result.stdout.removesuffix("\f").split("\f")
    if not any(len(re.findall(r"[^\W\d_]+", page)) >= 5 for page in pages):
        raise ValueError("No usable text layer found")
    return pages


def resolve(db, root, key, linked_base=None):
    records = []
    for attachment, path in attachments(db, root, key, linked_base):
        try:
            records.append((attachment, path, extract(path), None))
        except (ValueError, subprocess.TimeoutExpired) as error:
            records.append((attachment, path, [], str(error)))
    return records


def citations(item, attachment, page):
    return dict(title=item.title, doi=item.doi, item_key=item.key, attachment_key=attachment,
                item_link=item.link, pdf_page=page,
                page_link=f"zotero://open-pdf/library/items/{attachment}?page={page}")


def passages(page):
    # Keep nearby lines together for paragraphs and tables and preserve original spacing.
    lines = page.strip("\n").splitlines()
    for start in range(0, len(lines), 13):
        yield "\n".join(lines[start:start + 18]).strip("\n")


def make_index(path, items, records):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".index-", delete=False) as staging:
        staged = Path(staging.name)
    try:
        with closing(sqlite3.connect(staged)) as db, db:
            db.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY, title, abstract, doi, url);
                CREATE TABLE pages(item, attachment, page, text,
                                   PRIMARY KEY(item, attachment, page));
                CREATE VIRTUAL TABLE evidence USING fts5(
                    body, item UNINDEXED, attachment UNINDEXED, page UNINDEXED,
                    tokenize='porter unicode61'
                );
            """)
            db.executemany("INSERT INTO metadata VALUES (:key,:title,:abstract,:doi,:url)",
                           (asdict(item) for item in items.values()))
            for key, attachment, pages in records:
                db.executemany("INSERT INTO pages VALUES (?,?,?,?)", (
                    (key, attachment, page_no, page)
                    for page_no, page in enumerate(pages, 1)
                ))
                db.executemany("INSERT INTO evidence VALUES (?,?,?,?)", (
                    (passage, key, attachment, page_no)
                    for page_no, page in enumerate(pages, 1)
                    for passage in passages(page) if passage.strip()
                ))
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def has_indexed_evidence(path, key):
    if not path.exists():
        return False
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT 1 FROM evidence WHERE item=? LIMIT 1", (key,)).fetchone() is not None


def indexed_pages(path, key, attachment):
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='pages'").fetchone():
            return None
        item = db.execute("SELECT * FROM metadata WHERE key=?", (key,)).fetchone()
        if item is None:
            return None
        rows = db.execute("""
            SELECT attachment, text FROM pages WHERE item=?
            AND (? IS NULL OR attachment=?) ORDER BY attachment, page
        """, (key, attachment, attachment))
        selected = {}
        for attachment_key, page in rows:
            selected.setdefault(attachment_key, []).append(page)
        return (Item(*item), selected) if selected else None


def terms(query, limit=None):
    return list(dict.fromkeys(word for word in re.findall(r"[^\W_]+", query.casefold())
                              if word not in STOP and len(word) > 1))[:limit]


def match_expression(query):
    words = terms(query, limit=24)
    if not words:
        raise ValueError("Use at least one specific search term")
    return words, " OR ".join(f'"{word}"' for word in words)


def discover(items, query, limit, offset):
    _, match = match_expression(query)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("""
            CREATE VIRTUAL TABLE discovery USING fts5(
                key UNINDEXED, title, abstract, tokenize='porter unicode61'
            )
        """)
        db.executemany("INSERT INTO discovery VALUES (?, ?, ?)",
                       ((item.key, item.title, item.abstract) for item in items.values()))
        rows = db.execute("""
            SELECT key FROM discovery WHERE discovery MATCH ?
            ORDER BY bm25(discovery, 0, 2, 1), key LIMIT ? OFFSET ?
        """, (match, limit + 1, offset)).fetchall()
    results = []
    for (key,) in rows[:limit]:
        item = items[key]
        abstract = " ".join(item.abstract.split())
        results.append(dict(item_key=key, title=item.title, abstract=abstract[:1800],
                            abstract_truncated=len(abstract) > 1800, item_link=item.link,
                            doi=item.doi, url=item.url))
    return dict(items=results, next_offset=offset + limit if len(rows) > limit else None)


def search(path, query, item_filter, wide, limit, *, context=0):
    words, match = match_expression(query)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        items = [Item(*row) for row in db.execute("SELECT * FROM metadata")]
        scope = [item.key for item in items]
        if item_filter:
            unknown = set(item_filter) - set(scope)
            if unknown:
                raise ValueError(f"Items outside the index: {', '.join(sorted(unknown))}")
            scope = item_filter
        elif not wide:
            metadata = [(len(set(words) & set(terms(item.title + " " + item.abstract))), item.key)
                        for item in items]
            shortlist = [key for score, key in sorted(metadata, reverse=True) if score]
            if shortlist:
                scope = shortlist[:3]
        if not scope:
            return scope, []
        placeholders = ",".join("?" for key in scope)
        rows = db.execute(f"""
            SELECT body,item,attachment,page FROM evidence
            WHERE evidence MATCH ? AND item IN ({placeholders}) ORDER BY bm25(evidence)
        """, [match, *scope])
        by_key = {item.key: item for item in items}
        results, seen = [], set()
        for passage, key, attachment, page in rows:
            page_id = attachment, page
            if page_id in seen:
                continue
            seen.add(page_id)
            if context:
                row = db.execute("SELECT text FROM pages WHERE item=? AND attachment=? AND page=?",
                                 (key, attachment, page)).fetchone()
                if row:
                    start = row[0].find(passage)
                    if start >= 0:
                        following = row[0][start + len(passage):].splitlines(keepends=True)
                        passage += "".join(following[:context + 1]).rstrip("\n")
            results.append(citations(by_key[key], attachment, page) | {"passage": passage})
            if len(results) == limit:
                break
        return scope, results


def normalized_title(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def normalized_doi(text):
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", text.strip().casefold())


def lookup(items, title, doi="", key=""):
    requested_doi = normalized_doi(doi)
    requested_title = normalized_title(title)
    preferred = items.get(key)
    if not requested_doi and preferred:
        requested_doi = normalized_doi(preferred.doi)
    matches = {}
    if requested_doi:
        matches.update((item.key, item) for item in items.values()
                       if normalized_doi(item.doi) == requested_doi)
    if preferred and (not requested_doi or normalized_doi(preferred.doi) in ("", requested_doi)):
        matches.setdefault(preferred.key, preferred)
    if requested_title:
        for item in items.values():
            item_doi = normalized_doi(item.doi)
            if requested_doi and item_doi and item_doi != requested_doi:
                continue
            if normalized_title(item.title) == requested_title:
                matches.setdefault(item.key, item)
    return list(matches.values())
