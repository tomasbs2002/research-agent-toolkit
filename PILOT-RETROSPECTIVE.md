# Research toolkit pilot retrospective

**Status as of 30 November 2026:** Toolkit v0.1.8 is usable for supervised research. Tests established that compact evidence can preserve answer quality and cut input when supplied up front. Autonomous search still exceeded the full-PDF token baseline. Two live paper requests await import and confirmation. The design and results below are a baseline for a future system.

## Purpose and initial inventory

The pilot tested whether one shared agent toolkit could serve projects with independent settings, data, and decisions. VAA-Statements was the first research project. The capabilities were local Zotero evidence retrieval, a lightweight reference map, a live paper-access queue, and a terminal project launcher. The agent needs evidence during its own reasoning and planning as well as when the researcher explicitly asks a question. It should ask the researcher directly for input when needed.

The machine already had Codex CLI 0.172.0, GSD 1.20.1, a chat-based project picker, an existing session-mapping workflow, Zotero, Obsidian with Zotero Desktop Connector and Dataview configured, Poppler, Python with SQLite FTS5, and fzf. The initial read-only Zotero snapshot listed 79 PDF attachment records. Availability and readability of the entire library were outside the inventory. The pilot verified five selected PDFs with existing text layers. OCR and local model executables were absent from the checked PATH. No new package was required.

## Where each piece lives

| Component | Location and role |
| --- | --- |
| Shared implementation | `~/Projects/agent-toolkit`. The `projects` entry point calls `toolkit/cli.py`. `toolkit/papers.py` handles Zotero snapshots, PDF text, indexing, ranking, and citations. `toolkit/queue.py` reads and edits the Markdown request checklist. |
| Shared agent instructions | [research.md](research.md). The research launcher points Codex here. The workflow covers proactive evidence lookup, fallback order, study identity, and asking for help. |
| Terminal launcher | `~/.local/bin/projects` points to the toolkit entry point. `projects` opens a picker and starts Codex with `-C` set to the selected project. `projects add PATH`, `projects new PATH`, and `projects list` manage registration and project creation. The registry lives in `XDG_CONFIG_HOME/project-toolkit/projects.json` or `~/.config/project-toolkit/projects.json`. |
| Project settings | Each project has `.project-toolkit.toml` with a stable ID, workflow type, paths to the reference map and queue, selected Zotero keys, and optional Zotero locations. The VAA project also has an `AGENTS.md` entry pointing to the map and its researcher brief. |
| Project reference map | A short Obsidian note links to authoritative decisions, current plans, datasets, code, run artifacts, and selected Zotero evidence. VAA’s current map is `4_project/Obsidian - MasterResearch/11Project Reference Map.md`. Update the affected row when the source changes. |
| Project paper queue | VAA’s queue is `4_project/Obsidian - MasterResearch/08_WORKSPACE/Paper Requests.md`. These two vault paths reflect the November 30 reorganization. |
| Local evidence index | Rebuildable SQLite in the ignored project `.project-toolkit/` directory, or under `XDG_CACHE_HOME/project-toolkit/<project_id>` when overridden. Zotero retains the original papers. Each project has independent settings, index, and queue. |
| Research management | Obsidian holds detailed method and evaluation decisions. GSD is the project-level place for phases, dependencies, progress, and verification. The toolkit pilot itself is maintained in this repository. |

## How retrieval works

1. Check the project reference map, then search relevant Obsidian notes for clues. Imported literature notes contain stale Windows paths and may have unreliable metadata. Resolve current paper and attachment identities in Zotero.
2. `projects papers retrieve "query" --item ITEM_KEY` searches within a known paper. It uses indexed text if available and resolves the live PDF otherwise. Without the key, it ranks the personal Zotero library by title and abstract and searches a bounded candidate set locally. The default is three candidates, or six with `--wide`. A returned `next_offset` can be used to review another batch. `projects papers discover` returns titles and abstracts independently of the PDFs.
3. The toolkit copies the Zotero SQLite database and accompanying WAL into private temporary storage. It checks for concurrent changes and retries an unstable snapshot. Zotero records and files are read without modifying the library. The implementation resolves stored files and supported linked paths, extracts text and physical pages with Poppler, and uses SQLite FTS5 and BM25 for ranking. Known indexed items can be searched in a read-only Codex session. Live discovery and uncached PDFs need a writable temporary directory.
4. Each result carries original text, title, DOI when available, item and attachment keys, and a Zotero link to the physical PDF page. The combined command returns a few passages and includes nearby lines for context. `projects papers page ITEM START END` reads a bounded page range, with `--attachment` when needed. `projects papers index` refreshes the scoped cache. A ready, verified queue item joins that refresh. The workflow uses the original full paper only when selective reading cannot support an essential answer.
5. For a study-specific question, identify the study before searching for numerical results. Check the design, geography, intervention, or dataset, then carry the DOI or title through to the cited passage. Verify that the metric, group, and analysis match. If the accessible numbers belong to another study, flag the potential mismatch and keep the answer open. If several studies still fit, report the ambiguity or ask the researcher which one they mean.
6. Search online after local evidence is insufficient. An accessible primary table can answer the question. If the target study is identified and the necessary evidence is inaccessible, the agent creates a queue entry with a title, acquisition link, exact question, and DOI or key when known.

### Paper request life cycle

`queue add` first checks for a readable PDF on matching Zotero records. Matching considers DOI, title, and any known item key. The researcher can save the PDF normally in Zotero and tick **Ready** in Obsidian or use `projects papers queue ready ID`. The next queue check verifies the text and returns the resolved item, even if Zotero saved the PDF under a duplicate record. A readable PDF keeps the original question pending until the agent uses it and records a cited answer. The agent then marks it **Answered**. Requests are checked at session startup and research checkpoints. An image-only PDF is reported as lacking usable text.

The Dolezal request exercised this behavior with a real import. The original record `QHDAC24P` lacked an attachment. Zotero created `2XP4LMTC` with attachment `LX8IRAX5`. Initially the tool looked only at the old key. The copy was verified manually, the answer recorded, and the duplicate-matching logic then verified against both records. Page 4 distinguishes verifiable commitments from pledges that require a value judgment.

## Implementation history

| Version | Change |
| --- | --- |
| v0.1.0 | Initial launcher, registration and research starter, project map, Zotero-backed passage search, page citations, and Markdown queue. |
| v0.1.1 | Put the default cache and queue lock in the writable project so a project agent can refresh them. |
| v0.1.2 | Cache full page text to support indexed page verification in read-only sessions. |
| v0.1.3 | Search matching Zotero records for a readable copy instead of stopping at an older item key. |
| v0.1.4 | Add paginated title and abstract discovery and explicitly order the agent’s research steps. |
| v0.1.5 | Add the combined `retrieve` command for source discovery and PDF passage search in one call. |
| v0.1.6 | Include additional adjacent context after a test passage cut off a relevant example. |
| v0.1.7 | Add DOI to evidence output and add the study-identity and mismatch rules. |
| v0.1.8 | Strengthen identification before numerical search. Use distinctive methods and subject terms to identify the study, then search within it for the result. |

To test a change, invoke a development checkout’s `projects` script from a real project. Use an alternate cache when testing index changes. Tag a tested version and switch the launcher to that checkout. Projects using the shared launcher pick it up on their next launch. Roll back by repointing the launcher. A per-project version pin remains a design option.

## Verification and token benchmarks

Run the repeatable basic pilot check with `python3 check_pilot.py ~/Zotero`. It exercises project registration, reference map, queue transitions, PDF indexing, page verification, and a catalog update that is still in Zotero’s WAL. Additional temporary fixtures verified an image-only PDF, missing and newly readable attachments, duplicate Zotero records, resuming the original question, adjacent pages, and separation of project indexes and queues. The launcher test captured the directory argument using a Codex substitute. The live Obsidian checkbox and Zotero import were exercised with the Dolezal request.

### Benchmark method

Use fresh Codex sessions with the same settings and question. Compare a full extracted PDF with page markers, a compact packet provided up front, and an agent that runs the research workflow itself. A correct answer must contain the expected facts and attach them to the right physical PDF page. Report measured input tokens including cached input separately from answer quality. The full-PDF baseline starts with the correct paper, so it is a deliberately strong comparison for unknown-source questions. Each reported result is one run, not a statistical estimate.

The first paired test on Van Camp et al. used 36,248 input tokens with the full PDF and 23,079 with two relevant passages, a 36% reduction. An earlier search across the project index had surfaced the wrong study. A later three-case run confirmed 36–37% savings once the intended papers were identified. The autonomous Dolezal runs used 350,374 tokens with 15 shell calls in a read-only configuration that blocked live Zotero access, and 151,484 with nine shell calls in a guided run with discovery working.

### Five-question acceptance run

| Question | Full PDF input | Packet input | Autonomous input |
| --- | ---: | ---: | ---: |
| Van Camp et al., manifesto attention and VAA coverage | 36,424 | 23,615 | 99,086 |
| Lefevere and Walgrave, statement-selection simulation and hypotheses | 37,103 | 23,994 | 161,229 |
| Dolezal et al., objective and subjective pledges | 36,753 | 23,934 | 128,062 |
| Gemenis and Rosema, Dutch election turnout study | 35,951 | 24,048 | 97,185 |
| Walgrave et al., Flemish VAA simulation | 36,095 | 23,624 | 124,428 |

The turnout and Flemish simulation questions were held out from the original tuning cases. The VAA–manifesto result was checked on Van Camp’s PDF page 12, including 19 VAAs, 13 matched issue categories, r = −0.18, and p = .55. Its Zotero record and attachment title page report different study counts in the title, and the attachment filename describes another article. Citations refer to the verified attachment `499WGQX7` and actual page text.

The Dolezal packet value is from the context-fix retest. The first packet captured the distinction but clipped the example on page 4. The adjusted packet supported both. A separate run seeded with a plausible but wrong result recovered and cited the correct Van Camp paper. Across the five rows, packets saved roughly 33–35%. The median autonomous run used 124,428 input tokens versus 36,424 for the full-PDF baseline. The agent made five to nine shell calls per question. In a one-call comparison, the packet used 46,100 tokens versus 52,987 for the full-text command, whose output was truncated before a required example. That trial demonstrates the packet’s practical advantage under tool output limits, with unequal answer completeness.

### Missing-paper and study-identity benchmark

The researcher downloaded three distinct PDFs to Downloads. Two files were identical copies of the sports paper. The evaluation questions were prepared from specific passages and tables. Fresh sessions received only the questions, were instructed to exclude Downloads and benchmark files, and had local Zotero and live web search access. Their tool logs show no reads from Downloads.

| Case | Outcome before import | Input tokens |
| --- | --- | ---: |
| Kamstra and de Villiers, sports camera/radar placement | Identified the paper from the question and answered from public Table 2. No PDF request needed. [Publisher](https://www.mdpi.com/1424-8220/26/9/2809) | 246,298 |
| Souza et al., difficulty adjustment in Endless Space Shooter | Identified the paper and the relevant table. The preview did not show the figures, so the agent left them unresolved and proposed the correct request. [Publisher](https://doi.org/10.1016/j.entcom.2024.100842) | 245,452 |
| Coral occupancy, original wording | Found the intended DOI but answered from Poti et al.’s report. The report was subsequently confirmed as a valid answer to the original wording. [Poti et al. report](https://www.researchgate.net/publication/374841877_Data_Synthesis_and_Predictive_Modeling_of_Deep-sea_Coral_and_Hardbottom_Habitats_Offshore_of_the_Southeastern_US_Guiding_Efficient_Discovery_and_Protection_of_Sensitive_Benthic_Areas) | 389,845 |
| Van Camp et al., existing Zotero evidence | Answered from the local PDF and correctly issued no request. [Zotero page 12](zotero://open-pdf/library/items/499WGQX7?page=12) | 150,187 |

The coral case exposed a benchmark-design issue. The original question said southeastern U.S., which fits Poti’s Southeast Atlantic report. The intended Goyert paper covers the U.S. Gulf of Mexico coast. Both works use hierarchical occupancy models and report Nicella metrics. Poti’s Table 8 gives test-set AUC 0.99 and point-biserial correlation 0.33. Goyert’s Table 2 on physical PDF page 7 gives 0.95 and 0.57. Both are verified values for their respective studies.

Two fresh retests of the original wording again used the Poti report, at 374,487 and 324,202 input tokens. They missed the intended target but are valid for the wording. With only the geography corrected, and with the manually queued title and DOI excluded from the test workspace, the agent found the Goyert DOI independently, matched the abstract to the question, and proposed a PDF request because it could not verify Table 2. The corrected blind run used 258,941 input tokens. [Goyert et al., publisher abstract](https://onlinelibrary.wiley.com/doi/abs/10.1111/jbi.70371)

The live VAA queue holds Souza request `919d50f9` and Goyert request `0d1e790f`, each awaiting the researcher’s Zotero import and **Ready** confirmation. The sports paper has no request. Its public full text supplied the answer. A follow-up can use both coral studies in Zotero and ask region-specific questions, then omit the region to test whether the agent surfaces the ambiguity.

## What the pilot establishes and what remains open

- The toolkit supports supervised research now. It has cited local PDFs, answered from an accessible public source, and requested help when an identified source could not be verified online. The reference map, queue, and terminal launcher are useful independently of token savings.
- Supplying selected passages up front saves tokens. Autonomous retrieval has yet to beat the full-PDF baseline in ordinary Codex sessions. The evidence points to combining local search work and reducing follow-up calls. Compare total and cached input separately in future experiments.
- The current search is lexical and bounded. It can rank a plausible neighboring study above the intended source, omit relevant table rows from an excerpt, or overrun the token budget through repeated agent calls. Study identity is an agent instruction supported by returned metadata. It is not a numerical confidence score or an automatic guarantee.
- Scope remains the personal Zotero library and PDFs with usable text. OCR, local models, background queue monitoring, other workflow types, and a global cross-project search database are future options. Stable project IDs leave room for cross-project references while each project keeps its own data and decisions.
- The live resumption test remains open. Add the already downloaded papers to Zotero, tick **Ready** for the two pending requests, then confirm the agent resumes each question and cites the correct source. This can run alongside VAA’s GSD work.
- The future larger system has no requirements in this document. The pilot supplies working components, observed failure modes, and repeatable comparison cases.
