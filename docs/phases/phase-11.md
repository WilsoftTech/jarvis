# Phase 11 · Memory system

**Implementation · 100% complete** for opt-in local preferences and task history with scoped retrieval, provenance, retention and deletion of derived index entries. Semantic ranking is implemented and tested offline. No live embedding model is enabled, so the shipped default retrieval is full-text.

## Store

`apps/backend/memory/store.py` uses only the standard library. It keeps one SQLite file, `data/memory.sqlite3`, which Git ignores.

- **Records.** Each record has an owner, scope, origin, approval flag, text, creation time, optional expiry and app version. Records cannot be edited. A trigger rejects updates, and a check constraint rejects unapproved rows.
- **Scopes and provenance.** `preference` accepts only `operator_entry`, written by the operator through the CLI. `task_history` accepts only `agent_task`, written by the agent panel when its opt-in box is ticked. Model output has no origin and cannot write memory.
- **Retention.** Preferences are kept until forgotten unless `--days` is given. Task history expires after 90 days. Expired records are hidden from reads immediately and deleted when a store opens, on `purge`, or by `purge_expired()`.
- **Validation.** Text is 1 to 500 printable characters with whitespace collapsed. Text that looks like a credential, card number, key or long token is refused without echoing it. Each owner holds at most 10,000 records.
- **Owner.** The owner separates logical principals in one file and defaults to `operator`. It is not an operating-system boundary. The file inherits the protection of the Windows user profile.

## Derived indexes and deletion

| Index | Content | Removed by |
|---|---|---|
| `memory_lexical` | FTS5 with Porter stemming and secure delete | Trigger on record delete |
| `memory_vector` | Normalized float32 vector, model name and dimensions | Trigger and foreign key cascade |

Deleting a record removes both entries in the same transaction. `PRAGMA secure_delete` overwrites freed pages, and FTS5 secure delete removes tokens instead of leaving tombstones. The tests and the acceptance script check that forgotten text no longer appears anywhere in the database file. `orphans()` counts derived entries without a source and should always return zero.

## Retrieval

`store.view(*scopes)` returns a view bound to one owner and a fixed set of scopes. Listing, search, lookup and deletion all go through a view. Owner, scope and expiry are filtered in the same SQL statement that selects candidates, so out-of-scope records never enter a ranked list. BM25 term weights still use statistics from the whole local index.

- **Lexical.** Query words become quoted literal terms. FTS operators and quotes in the query have no effect.
- **Semantic.** With an `Embedder`, records are embedded when saved. A query is compared only with in-scope vectors from the same model and dimensions. Matches below a cosine similarity of 0.5 are dropped. Lexical and semantic lists are combined with reciprocal rank fusion. If the embedder fails or returns invalid vectors, the record is still saved and search falls back to full-text. `index_missing()` fills vectors later.

## Using memory

```powershell
uv run --locked python -B -m apps.backend.memory remember "Use metric units for weather"
uv run --locked python -B -m apps.backend.memory search "which units" --scope preference
uv run --locked python -B -m apps.backend.memory list
uv run --locked python -B -m apps.backend.memory forget 1
uv run --locked python -B -m apps.backend.memory forget --all task_history
uv run --locked python -B -m apps.backend.memory purge
```

In the supervised agent panel, tick **Remember the outcome in local task history** before starting a task. The saved record lists the outcome, the verified step count and the planned step names. It never contains the note text. Tasks that end with the emergency stop are not recorded.

## Retrieval evaluation

```powershell
uv run --locked python -B -m scripts.eval_memory
```

The evaluation stores 16 synthetic facts across both scopes and runs 28 queries. Every query also runs in the view that excludes its scope. Results from the full-text index on 18 December 2026:

| Group | Queries | Recall@1 | Recall@3 | MRR@3 |
|---|---|---|---|---|
| Shared keywords | 10 | 1.00 | 1.00 | 1.00 |
| Inflected forms | 6 | 1.00 | 1.00 | 1.00 |
| Paraphrases | 12 | 0.17 | 0.25 | 0.21 |
| All | 28 | 0.64 | 0.68 | 0.66 |

There were no out-of-scope results. Full-text retrieval is reliable for shared words and inflections but misses most paraphrases. That is the case for a semantic index. The local Ollama 0.40.23 server refused embedding requests for the approved `qwen3:1.7b` model, and `ollama serve` has no option to enable them. A live semantic evaluation needs either a different server configuration or a dedicated embedding model. Both need separate approval.

## Verification

```powershell
uv run --locked --extra backend --extra browser pytest -q -W error
uv run --locked python -B -m scripts.test_memory
```

The acceptance script runs in three interpreters. The first saves preferences for two owners and one task history record, then exits. The second reopens the file and checks 14 conditions. Facts are retrieved after restart by full-text search and, through a fixture embedder, by vector search. Provenance is intact. Each scope view excludes the other scope, and the other owner's records are neither readable nor deletable. A forgotten record loses its lexical and vector entries, cannot be retrieved and is absent from the file. Clearing task history by scope leaves no orphaned entries and does not touch the other owner. All 14 checks passed on 18 December 2026.

Offline tests cover restart retrieval and provenance, stemming, scope and owner isolation for reads and deletes, removal of derived entries and raw content, retention and purging, rejected text and credential patterns, provenance and scope mismatches, limits, literal query syntax, immutability, schema version checks, semantic fusion and fallback, untrusted embedder output, model changes, content-free log events, the task history summary and the CLI. A separate CLI run saved, refused a password, searched across scopes and forgot a record across process invocations. The agent panel opened with the new checkbox in a startup smoke check.

## Limitations

- **No live semantic model.** Vector search is verified only with deterministic fixture embedders. The similarity floor of 0.5 is a starting value that must be tuned against a real model.
- **Not checked by hand.** Saving task history from the panel was not exercised by clicking through a task. Both the summary function and the store write are tested.
- **Ranking statistics.** BM25 weights use term statistics from the whole file. Other scopes and owners can slightly change result order, but never appear in results.
- **Storage remnants.** Secure delete overwrites SQLite pages. The rollback journal is deleted after each commit and is not overwritten. SSD wear levelling, backups and Windows file history may keep earlier copies.
- **Readers.** Only the CLI reads memory. The desktop assistant, voice panel and model prompts do not use it yet. Credential detection uses patterns and can miss secrets written in other forms.

See [ADR 013](../decisions/ADR-013.md).
