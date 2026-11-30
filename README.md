# Research Agent Toolkit

Research Agent Toolkit is a Linux command-line launcher and local Zotero evidence workflow for Codex. It gives each research project its own reference map, paper request checklist, and search index.

## Quickstart

You need Python 3.11 or later with SQLite FTS5, Poppler’s `pdftotext`, and a local Zotero library with PDF attachments. Codex CLI is required to launch an agent. Obsidian and `fzf` are optional. A Markdown editor and the numbered picker work too.

```sh
git clone https://github.com/tomasbs2002/research-agent-toolkit.git
cd research-agent-toolkit
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/projects" "$HOME/.local/bin/projects"
```

Make sure `~/.local/bin` is on your `PATH`. If `projects` already exists there, use `./projects` from the checkout or choose a different symlink name.

```sh
projects new "$HOME/my-research"
cd "$HOME/my-research"
projects map
projects papers retrieve "your research question"
```

`projects new` creates and registers a research starter in a new directory. For an existing project, use `projects add PATH` and add the configuration and notes described below. Run `projects list` to show registered projects. Run `projects` to pick one and start Codex in that directory.

## Evidence commands

From a research project:

```sh
projects map
projects papers retrieve "manifesto issue attention"
projects papers retrieve "manifesto issue attention" --item N6E5Z3EP
projects papers index
projects papers search "manifesto issue attention correlation"
projects papers search "manifesto issue attention correlation" --wide
projects papers page N6E5Z3EP 12 --attachment 499WGQX7
projects papers queue check
```

Retrieval searches Zotero titles and abstracts, extracts text from a few candidate PDFs, and returns original passages with Zotero page links. Use `--item` to search a known paper, `--wide` to check more candidates, or the returned `next_offset` in a follow-up. Cached text is used for known indexed items. Live discovery and uncached PDFs need a writable temporary directory for the Zotero snapshot.

For study-specific results, the workflow uses the paper’s DOI or title to check source identity before answering. It flags a potential mismatch if the available result belongs to another study.

The separate `discover` command searches Zotero titles and abstracts without reading PDF attachments. For a promising paper outside the project index, use `projects papers index --item ITEM_KEY` before searching inside it.

Use the Obsidian queue's **Ready** checkbox or `projects papers queue ready ID` after adding a PDF to Zotero. The next check looks for a readable PDF across matching records using DOI, title, and any known item key. After resolving the question, use `projects papers queue answered ID`. See [research.md](research.md) for Codex's workflow.

## Project configuration

For an existing project, create `.project-toolkit.toml` at its root:

```toml
project_id = "my-research"
workflow = "research"
reference_map = "Reference Map.md"
paper_queue = "Paper Requests.md"
items = []
```

Create the reference note and an empty queue file or let the first paper request create the queue. Add the cache directory `.project-toolkit/` to the project’s ignore file if it uses Git.

The project root contains `.project-toolkit.toml`. Give each project a unique `project_id`, a `workflow` of `research`, and set `reference_map`, `paper_queue`, and `items` (the personal Zotero item keys to index). Paths to the notes are relative to the project. Set `zotero_dir` when its data directory differs from `~/Zotero`, and optionally `zotero_linked_base` for relative linked PDFs. A ready request with a matching Zotero item also joins the project index on refresh.

The launcher registry is under `XDG_CONFIG_HOME/project-toolkit` (default `~/.config/project-toolkit`). Indexes are rebuildable and kept in the project’s ignored `.project-toolkit/` directory, or under `XDG_CACHE_HOME/project-toolkit/<project_id>` when explicitly set. The index stores the original text layer by page so search and page lookup can run in read-only sessions. Refresh it after PDF changes. A PDF with no usable text may need separate OCR. The pilot supports the personal Zotero library.

## Develop and release

Start with the version checked out in this repository. Link its `projects` entrypoint from a directory on `PATH` for normal use. Test a new version from a separate checkout by invoking that checkout's `projects` entrypoint from an existing project. Set `XDG_CACHE_HOME` to a test directory when changes affect the index. Tag a tested release and point the launcher symlink to its checkout. Switching the symlink back rolls back the shared version. Keep the project files and Zotero keys as they are when updating the toolbox.

## Pilot results and license

The [pilot retrospective](PILOT-RETROSPECTIVE.md) records what was built, the evaluation cases and token measurements, and the limitations observed during VAA-Statements testing. The optional `check_pilot.py` script needs the pilot’s Zotero attachment. The example commands with Zotero keys also require the corresponding local records.

Released under the [MIT License](LICENSE).
