"""Exercise the toolkit against the VAA test paper and a temporary Zotero fixture."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().with_name("projects")
KEY = "N6E5Z3EP"
ATTACHMENT = "499WGQX7"


def main():
    zotero = Path(sys.argv[1]).expanduser().resolve()
    source = next((zotero / "storage" / ATTACHMENT).glob("*.pdf"))
    with tempfile.TemporaryDirectory(prefix="project-toolkit-test-") as directory:
        base = Path(directory)
        environment = os.environ | {
            "XDG_CONFIG_HOME": str(base / "config"),
            "XDG_CACHE_HOME": str(base / "cache"),
        }

        def run(*arguments, cwd=base):
            return subprocess.check_output([str(TOOL), *arguments], env=environment, cwd=cwd, text=True)

        project = base / "Test Research"
        run("new", str(project))
        assert json.loads(run("list"))["test-research"]["path"] == str(project)
        assert "# Reference map" in run("map", cwd=project)
        library = base / "Zotero"
        placement = library / "storage" / ATTACHMENT
        placement.mkdir(parents=True)
        source_db = zotero / "zotero.sqlite"
        for suffix in ("", "-wal"):
            path = source_db.with_name(source_db.name + suffix)
            if path.exists():
                shutil.copyfile(path, library / path.name)
        config = project / ".project-toolkit.toml"
        text = config.read_text()
        config.write_text(text.replace("items = []", f'items = ["{KEY}"]') + f'zotero_dir = "{library}"\n')

        def papers(*args):
            return json.loads(run("papers", *args, cwd=project))

        title = "The content and formulation of policy statements in Voting Advice Applications"
        request = ("queue", "add", "--item", KEY, "--title", title, "--link", "https://example.org",
                   "--question", "How did the authors test issue attention?")
        opened = papers(*request)
        request_id = opened["id"]
        assert opened["status"] == "requested"
        assert papers(*request)["status"] == "already-requested"
        assert papers("queue", "check")[0]["status"] == "waiting-for-user"
        papers("queue", "ready", request_id)
        assert papers("queue", "check")[0]["status"] == "ready-pdf-unreadable"
        shutil.copyfile(source, placement / source.name)
        assert papers("queue", "check")[0]["status"] == "verified-answer-pending"
        assert papers(*request)["status"] == "already-readable"
        indexed = papers("index")
        assert indexed["items"][0]["attachments"][0]["pdf_pages"] == 23
        result = papers("search", "manifesto issue attention CMP significant correlation", "--wide")
        passage = next(row for row in result["passages"] if row["pdf_page"] == 12)
        assert passage["attachment_key"] == ATTACHMENT and "p=.55" in passage["passage"]
        assert "p=.55" in papers("page", KEY, "12", "--attachment", ATTACHMENT)[0]["passage"]
        papers("queue", "answered", request_id)
        assert papers("queue", "check")[0]["status"] == "answered"

        # Ensure a recently committed catalog change is visible even if it is still in the WAL.
        with sqlite3.connect(library / "zotero.sqlite") as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("UPDATE itemDataValues SET value='Pilot WAL title revised' WHERE value LIKE 'The content and formulation of policy statements in Voting Advice Applications. A comparative analysis of 27 VAAs.%'")
            db.commit()
            assert papers("index")["items"][0]["title"] == "Pilot WAL title revised"
    print("Project registration, reference map, queue, retrieval, page verification, and WAL refresh passed.")


if __name__ == "__main__":
    main()
