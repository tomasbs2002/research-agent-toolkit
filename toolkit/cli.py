"""Command line interface for the shared project toolkit."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from toolkit import papers, queue

CONFIG = ".project-toolkit.toml"


class Project:
    def __init__(self):
        import tomllib
        for root in [Path.cwd(), *Path.cwd().parents]:
            config = root / CONFIG
            if config.is_file():
                break
        else:
            raise ValueError(f"No {CONFIG} found in this directory or its parents")
        values = tomllib.loads(config.read_text())
        self.id = values["project_id"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", self.id):
            raise ValueError("Use a lowercase project ID with letters, digits, and hyphens")
        self.workflow = values["workflow"]
        self.root = root
        self.pilot = list(dict.fromkeys(values.get("items", [])))
        self.zotero = Path(values.get("zotero_dir", "~/Zotero")).expanduser().resolve()
        linked = values.get("zotero_linked_base")
        self.linked_base = Path(linked).expanduser().resolve() if linked else None
        self.map = self.root / values["reference_map"]
        self.queue = self.root / values["paper_queue"]
        cache = os.getenv("XDG_CACHE_HOME")
        self.cache = (Path(cache).expanduser() / "project-toolkit" / self.id
                      if cache else root / ".project-toolkit").resolve()
        self.index = self.cache / "evidence.sqlite"
        self.queue_lock = self.cache / "queue.lock"

    @contextmanager
    def catalog(self):
        with papers.zotero_snapshot(self.zotero) as db:
            yield db, papers.catalog(db)

    def resolve(self, db, key):
        return papers.resolve(db, self.zotero, key, self.linked_base)


def output(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def attachment_status(records):
    return [dict(attachment_key=key, readable=bool(pages),
                 pdf_pages=len(pages), error=error) for key, _, pages, error in records]


def index(project, extra_items):
    with project.catalog() as (db, catalog):
        selected = dict.fromkeys([*project.pilot, *extra_items])
        for entry in queue.entries(queue.read(project.queue)):
            if entry["ready"]:
                matches = request_matches(catalog, entry)
                match, _ = find_attachment(project, db, matches)
                if match:
                    selected[match.key] = None
        items, records, status = {}, [], []
        for key in selected:
            if key not in catalog:
                status.append(dict(item_key=key, error="Item absent from the personal Zotero library"))
                continue
            items[key] = catalog[key]
            resolved = project.resolve(db, key)
            records.extend((key, attachment, pages) for attachment, _, pages, _ in resolved if pages)
            status.append(dict(item_key=key, title=catalog[key].title,
                               attachments=attachment_status(resolved)))
    papers.make_index(project.index, items, records)
    output(dict(project=project.id, items=status))


def search(project, args):
    if not project.index.exists():
        raise ValueError("Run 'projects papers index' first")
    scope, results = papers.search(project.index, args.query, args.item, args.wide, args.limit)
    output(dict(searched_items=scope, passages=results))


def retrieve(project, args):
    if args.item and args.offset:
        raise ValueError("Use --offset only when discovering papers")
    if args.offset < 0:
        raise ValueError("Use a nonnegative offset")
    papers.match_expression(args.query)
    if args.item and papers.has_indexed_evidence(project.index, args.item):
        _, passages = papers.search(project.index, args.query, [args.item], False, args.limit, context=6)
        output(dict(checked={args.item: "searched cached PDF text"}, passages=passages))
        return

    with project.catalog() as (db, catalog):
        if args.item:
            if args.item not in catalog:
                raise ValueError(f"Zotero item {args.item} was not found")
            candidates, next_offset = [catalog[args.item]], None
        else:
            discovery = papers.discover(catalog, args.query, 6 if args.wide else 3, args.offset)
            candidates = [catalog[row["item_key"]] for row in discovery["items"]]
            next_offset = discovery["next_offset"]
        checked, records, items = {}, [], {}
        for item in candidates:
            attachments = project.resolve(db, item.key)
            readable = [(item.key, key, pages) for key, _, pages, _ in attachments if pages]
            if readable:
                checked[item.key] = "searched PDF text"
                items[item.key] = item
                records.extend(readable)
            elif attachments:
                checked[item.key] = attachment_status(attachments)
            else:
                checked[item.key] = "no PDF attachment"

    passages = []
    if records:
        with TemporaryDirectory(prefix="evidence-") as directory:
            index_path = Path(directory) / "evidence.sqlite"
            papers.make_index(index_path, items, records)
            hits = [papers.search(index_path, args.query, [key], False, args.limit, context=6)[1]
                    for key in items]
            # Give the leading paper room for both methods and results, while
            # keeping space for a second paper when the metadata ranking is wrong.
            hits = [results for results in hits if results]
            if hits:
                passages.extend(hits[0][:2])
                for rank in range(args.limit):
                    for number, results in enumerate(hits):
                        if rank < len(results) and (number or rank >= 2):
                            passages.append(results[rank])
    output(dict(checked=checked, next_offset=next_offset, passages=passages[:args.limit]))


def page(project, args):
    indexed = papers.indexed_pages(project.index, args.item, args.attachment)
    if indexed:
        item, readable = indexed
    else:
        with project.catalog() as (db, catalog):
            item = catalog.get(args.item)
            if not item:
                raise ValueError(f"Zotero item {args.item} was not found")
            records = [record for record in project.resolve(db, item.key)
                       if not args.attachment or record[0] == args.attachment]
        readable = {key: pages for key, _, pages, _ in records if pages}
    if len(readable) != 1:
        options = ", ".join(readable)
        raise ValueError(f"Expected one readable attachment. Use --attachment when there are several. {options}")
    key, pages = next(iter(readable.items()))
    last = args.end or args.start
    if not 1 <= args.start <= last <= len(pages):
        raise ValueError(f"Page range must be between 1 and {len(pages)}")
    if last - args.start >= 5:
        raise ValueError("Request at most five pages at a time")
    output([papers.citations(item, key, number) | {"passage": pages[number - 1]}
            for number in range(args.start, last + 1)])


def request_matches(catalog, entry):
    return papers.lookup(catalog, entry["Title"], entry["DOI"], entry["Zotero item"])


def find_attachment(project, db, matches):
    checked = {}
    for item in matches:
        attachments = attachment_status(project.resolve(db, item.key))
        checked[item.key] = attachments
        if any(attachment["readable"] for attachment in attachments):
            return item, checked
    return None, checked


def queue_add(project, args):
    if urlparse(args.link).scheme not in {"http", "https"}:
        raise ValueError("Provide an HTTP(S) acquisition link")
    if args.item and not papers.KEY.fullmatch(args.item):
        raise ValueError("Provide a Zotero item key with eight letters or digits")
    if not args.title.strip() or not args.question.strip():
        raise ValueError("Title and question are required")
    with project.catalog() as (db, catalog):
        matches = papers.lookup(catalog, args.title, args.doi, args.item)
        match, checked = find_attachment(project, db, matches)
        if match:
            output(dict(status="already-readable", item_key=match.key, attachments=checked[match.key]))
            return
        key = matches[0].key if matches else args.item
    with queue.edit(project.queue, project.queue_lock) as original:
        request_id, created = queue.add(
            project.queue, original, args.title, args.link, args.question, args.doi, key
        )
    output(dict(id=request_id, status="requested" if created else "already-requested",
                queue=str(project.queue), question=args.question))


def queue_status(project, entry, db, catalog):
    data = dict(id=entry["id"], title=entry["Title"], question=entry["Question"],
                link=entry["Link"], status="waiting-for-user")
    if entry["answered"]:
        return data | {"status": "answered"}
    if not entry["ready"]:
        return data
    matches = request_matches(catalog, entry)
    if not matches:
        return data | {"status": "ready-item-not-found"}
    match, checked = find_attachment(project, db, matches)
    if match:
        return data | {"status": "verified-answer-pending", "item_key": match.key,
                       "attachments": checked[match.key]}
    status = "ready-pdf-unreadable" if any(checked.values()) else "ready-pdf-missing"
    return data | {"status": status, "matches": list(checked),
                   "attachments": [attachment for records in checked.values() for attachment in records]}


def queue_command(project, args):
    if args.queue_action == "add":
        return queue_add(project, args)
    if args.queue_action == "check":
        entries = list(queue.entries(queue.read(project.queue)))
        if not any(entry["ready"] and not entry["answered"] for entry in entries):
            output([queue_status(project, entry, None, None) for entry in entries])
            return
        with project.catalog() as (db, catalog):
            output([queue_status(project, entry, db, catalog) for entry in entries])
        return
    with queue.edit(project.queue, project.queue_lock) as original:
        entry = next((entry for entry in queue.entries(original) if entry["id"] == args.id), None)
        if entry is None:
            raise ValueError("There is no request with that ID")
        if args.queue_action == "ready":
            queue.tick(project.queue, original, entry, "Ready")
        elif not entry["answered"]:
            with project.catalog() as (db, catalog):
                status = queue_status(project, entry, db, catalog)
            if status["status"] != "verified-answer-pending":
                raise ValueError(f"Verify the PDF before closing the question. {status}")
            queue.tick(project.queue, original, entry, "Answered")
        output(dict(id=args.id, status="ready" if args.queue_action == "ready" else "answered"))


def registry_path():
    return Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config")) / "project-toolkit" / "projects.json"


def project_id(name):
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def register(path, name, workflow):
    if not path.is_dir():
        raise ValueError(f"Project directory does not exist: {path}")
    if any(char in name for char in "\t\r\n"):
        raise ValueError("Use a single line for the project name")
    registry = registry_path()
    lock = registry.with_suffix(".lock")
    with queue.edit(registry, lock) as original:
        data = json.loads(original) if registry.exists() else {}
        key = project_id(name)
        if not key or (key in data and data[key]["path"] != str(path)):
            raise ValueError("Choose a unique project name")
        data[key] = dict(name=name, path=str(path), workflow=workflow)
        queue.replace(registry, original, json.dumps(data, indent=2) + "\n")
    return key


def new_project(path, name):
    if not project_id(name):
        raise ValueError("Choose a name with at least one letter or digit")
    registry = registry_path()
    if registry.exists() and project_id(name) in json.loads(registry.read_text()):
        raise ValueError("Choose a unique project name")
    path.mkdir()
    (path / CONFIG).write_text(
        f'project_id = "{project_id(name)}"\nworkflow = "research"\n'
        'reference_map = "Reference Map.md"\npaper_queue = "Paper Requests.md"\nitems = []\n'
    )
    (path / ".gitignore").write_text(".project-toolkit/\n")
    (path / "Reference Map.md").write_text("# Reference map\n\nLink to current project decisions, data, documents, and code here.\n")
    (path / "Paper Requests.md").write_text(queue.HEADER)
    (path / "AGENTS.md").write_text("# Project instructions\n\nRead [Reference Map.md](<Reference Map.md>). "
                                    "Follow the research instructions from the project launcher.\n")
    return register(path, name, "research")


def launch(path, workflow):
    if not path.is_dir():
        raise ValueError(f"Project directory does not exist: {path}")
    if workflow == "research":
        guide = Path(__file__).resolve().parent.parent / "research.md"
        prompt = f"Read the shared research instructions at {guide} and use them for this session."
        os.execvp("codex", ["codex", "-C", str(path), prompt])
    os.execvp("codex", ["codex", "-C", str(path)])


def choose():
    registry = registry_path()
    data = json.loads(registry.read_text()) if registry.exists() else {}
    options = {f"{row['name']}  [{key}]": row for key, row in data.items()}
    new = "+ New project"
    labels = [*sorted(options, key=str.casefold), new]
    if shutil.which("fzf"):
        picked = subprocess.run(["fzf", "--prompt", "Project > "],
                                input="\n".join(labels), text=True, stdout=subprocess.PIPE)
        if picked.returncode:
            return
        label = picked.stdout.strip()
    else:
        for number, label in enumerate(labels, 1):
            print(f"{number}. {label}")
        choice = input("Project number (Enter to exit): ").strip()
        if not choice:
            return
        if not choice.isdigit() or not 1 <= int(choice) <= len(labels):
            raise ValueError("Choose a number from the menu")
        label = labels[int(choice) - 1]
    if label == new:
        name = input("Project name: ").strip()
        path = Path(input(f"Directory (default ~/Projects/{name}): ").strip()
                    or Path.home() / "Projects" / name).expanduser().resolve()
        new_project(path, name)
        launch(path, "research")
    else:
        row = options[label]
        launch(Path(row["path"]), row["workflow"])


def limited(value):
    number = int(value)
    if not 1 <= number <= 10:
        raise argparse.ArgumentTypeError("choose between 1 and 10 passages")
    return number


def parser():
    cli = argparse.ArgumentParser(prog="projects")
    commands = cli.add_subparsers(dest="command")
    add = commands.add_parser("add", help="register an existing folder")
    add.add_argument("path", type=Path)
    add.add_argument("--name")
    add.add_argument("--workflow", choices=["research", "plain"], default="research")
    new = commands.add_parser("new", help="create and register a research project")
    new.add_argument("path", type=Path)
    new.add_argument("--name")
    commands.add_parser("list", help="list the registered projects")
    commands.add_parser("map", help="show the current project's reference map")
    literature = commands.add_parser("papers", help="work with evidence and paper requests")
    actions = literature.add_subparsers(dest="action", required=True)
    refresh = actions.add_parser("index", help="refresh the scoped index from Zotero")
    refresh.add_argument("--item", action="append", default=[],
                         help="include an additional Zotero item in this refresh")
    find_abstracts = actions.add_parser("discover", help="search titles and abstracts across Zotero")
    find_abstracts.add_argument("query")
    find_abstracts.add_argument("--limit", type=limited, default=4)
    find_abstracts.add_argument("--offset", type=int, default=0)
    find = actions.add_parser("search", help="retrieve ranked original passages")
    find.add_argument("query")
    find.add_argument("--wide", action="store_true")
    find.add_argument("--item", action="append")
    find.add_argument("--limit", type=limited, default=3)
    combined = actions.add_parser("retrieve", help="discover and search PDFs in one call")
    combined.add_argument("query")
    combined.add_argument("--item", help="search only this Zotero item")
    combined.add_argument("--limit", type=limited, default=3)
    combined.add_argument("--offset", type=int, default=0)
    combined.add_argument("--wide", action="store_true", help="check more candidate PDFs")
    read = actions.add_parser("page", help="read a specific PDF page or page range")
    read.add_argument("item")
    read.add_argument("start", type=int)
    read.add_argument("end", type=int, nargs="?")
    read.add_argument("--attachment")
    requests = actions.add_parser("queue", help="manage requests for missing evidence")
    queue_actions = requests.add_subparsers(dest="queue_action", required=True)
    request = queue_actions.add_parser("add")
    for field in ["title", "link", "question"]:
        request.add_argument(f"--{field}", required=True)
    request.add_argument("--doi", default="")
    request.add_argument("--item", default="")
    queue_actions.add_parser("check")
    for action in ["ready", "answered"]:
        queue_actions.add_parser(action).add_argument("id")
    return cli


def main():
    args = parser().parse_args()
    try:
        if args.command is None:
            choose()
        elif args.command in {"add", "new"}:
            path = args.path.expanduser().resolve()
            name = args.name or path.name
            key = register(path, name, args.workflow) if args.command == "add" else new_project(path, name)
            print(f"{key}: {path}")
        elif args.command == "list":
            registry = registry_path()
            output(json.loads(registry.read_text()) if registry.exists() else {})
        else:
            project = Project()
            if args.command == "map":
                print(project.map.read_text(), end="")
            elif args.action == "index":
                index(project, args.item)
            elif args.action == "discover":
                if args.offset < 0:
                    raise ValueError("Use a nonnegative offset")
                with project.catalog() as (_, catalog):
                    output(papers.discover(catalog, args.query, args.limit, args.offset))
            elif args.action == "search":
                search(project, args)
            elif args.action == "retrieve":
                retrieve(project, args)
            elif args.action == "page":
                page(project, args)
            else:
                queue_command(project, args)
    except (ValueError, OSError, KeyError, sqlite3.Error, EOFError) as error:
        print(f"projects: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
