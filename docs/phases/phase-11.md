# Phase 11 · Memory system

**Implementation · 100% complete** for opt-in local preferences and task history with scoped full-text and semantic retrieval, provenance, retention and deletion of derived index entries.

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

- **Full-text.** Query words become quoted literal terms, so FTS operators and quotes have no effect. Common question words and pronouns such as "what", "do" and "my" are dropped because they match almost every record.
- **Semantic.** With an embedder, records are embedded when saved and queries are embedded when searched. A query is compared only with in-scope vectors from the same model and dimensions. Matches below a cosine similarity of 0.45 are dropped. The two ranked lists are combined with reciprocal rank fusion. If the embedder fails or returns invalid vectors, the record is still saved and search falls back to full-text. `index_missing()` adds vectors later.

## Embedding model

`apps/backend/memory/embedding.py` uses the operator-approved `qwen3-embedding:0.6b` in local Ollama. It was downloaded on 18 December 2026 with operator approval. The model is Q8_0, has 596 million parameters and 1,024 dimensions, and is 639,150,858 bytes in Ollama's catalog. Qwen publishes Qwen3-Embedding under Apache 2.0. Ollama reported no license text locally.

The adapter follows the inference adapter. It checks the model tag and SHA-256 digest before sending any text, targets 127.0.0.1:11434 only, ignores proxies and refuses redirects. It sends at most 32 texts per request, limits responses to 4 MB and requires 1,024-dimension vectors from the expected model. Queries carry a retrieval instruction, as the model expects. Stored passages do not. It needs the backend extra for HTTPX. Without the extra the CLI uses full-text only. The `qwen3:1.7b` chat model could not serve embeddings on Ollama 0.40.23.

## Using memory

```powershell
uv run --locked --extra backend python -B -m apps.backend.memory remember "Use metric units for weather"
uv run --locked --extra backend python -B -m apps.backend.memory search "what temperature scale should you use"
uv run --locked --extra backend python -B -m apps.backend.memory list
uv run --locked --extra backend python -B -m apps.backend.memory forget 1
uv run --locked --extra backend python -B -m apps.backend.memory forget --all task_history
uv run --locked --extra backend python -B -m apps.backend.memory index
uv run --locked python -B -m apps.backend.memory --no-semantic search "metric"
```

Each search result names the method that found it: `lexical`, `semantic` or `hybrid`. `--no-semantic` sends nothing to the model. A search adds missing vectors first, so records saved while Ollama was stopped, or saved by the agent panel, become searchable by meaning. `index` does the same on request.

In the supervised agent panel, tick **Remember the outcome in local task history** before starting a task. The saved record lists the outcome, the verified step count and the planned step names. It never contains the note text. The panel does not contact the model. Tasks that end with the emergency stop are not recorded.

## Retrieval evaluation

```powershell
uv run --locked python -B -m scripts.eval_memory
uv run --locked --extra backend python -B -m scripts.eval_memory --semantic
```

The evaluation stores 16 synthetic facts across both scopes and runs 28 queries. Every query also runs in the view that excludes its scope. Four further questions have no saved answer. Results on 18 December 2026 with the shipped settings:

| Recall@1 / Recall@3 | Shared keywords (10) | Inflected forms (6) | Paraphrases (12) | All (28) |
|---|---|---|---|---|
| Full-text | 1.00 / 1.00 | 1.00 / 1.00 | 0.17 / 0.17 | 0.64 / 0.64 |
| Semantic only | 1.00 / 1.00 | 1.00 / 1.00 | 0.92 / 1.00 | 0.96 / 1.00 |
| Fused (shipped) | 1.00 / 1.00 | 1.00 / 1.00 | 0.83 / 1.00 | 0.93 / 1.00 |

There were no out-of-scope results. After removing common words, no unanswerable question returned a full-text result. Previously three of four did. Indexing 16 facts took 1.8 seconds. Embedding and ranking a query took a median of 216 ms and at most 253 ms on the Core Ultra 5 115U.

**Similarity floor.** Correct top results scored between 0.468 and 0.659 at the median. The only wrong top result scored 0.513, and the best unanswerable question scored 0.525. The ranges overlap, so no floor separates them cleanly. At 0.45 all 27 correct results were kept and one of four unanswerable questions still returned a record. At 0.50 one correct result was lost. At 0.55 five were lost. 0.45 favours recall because each result shows its text and the operator decides.

**Fusion.** Semantic ranking alone was slightly better on paraphrases. Fusion keeps exact and inflected matches when the model is unavailable or ranks a near neighbour first. Weighting the semantic list twice as heavily made no difference on this set.

## Verification

```powershell
uv run --locked --extra backend --extra browser pytest -q -W error
uv run --locked python -B -m scripts.test_memory
uv run --locked --extra backend python -B -m scripts.test_memory --live
```

The acceptance script runs in three interpreters. The first saves preferences for two owners and one task history record, then exits. The second reopens the file and checks 14 conditions. Facts are retrieved after restart by full-text search and by meaning. Provenance is intact. Each scope view excludes the other scope, and the other owner's records are neither readable nor deletable. A forgotten record loses its full-text and vector entries, cannot be retrieved and is absent from the file. Clearing task history by scope leaves no orphaned entries and does not touch the other owner. All 14 checks passed on 18 December 2026 with the fixture embedder and with the live model.

Offline tests cover restart retrieval and provenance, stemming, scope and owner isolation for reads and deletes, removal of derived entries and raw content, retention and purging, rejected text and credential patterns, provenance and scope mismatches, limits, literal query syntax and common-word queries, immutability, schema version checks, semantic fusion and fallback, untrusted embedder output, model changes, content-free log events, the task history summary and the CLI. Adapter tests use a mock transport. They check that an unpinned model receives no text, and they cover batching, the query instruction, malformed and oversized responses, server errors, refused connections and the store fallback. Without the backend extra, the adapter tests skip and the remaining 34 pass. A live CLI run found a paraphrased preference, added a missing vector during search and forgot both records. The agent panel opened with the new checkbox in a startup smoke check.

## Limitations

- **Scan cost.** Vector ranking scans every in-scope vector. At the 10,000-record limit it took 0.27 s, against 13 ms for full-text. Phase 14 stores 512 of the 1,024 values, which kept fused recall unchanged and brought search to a p95 of 463 ms including query embedding. See [Phase 14](phase-14.md).
- **Small evaluation.** The facts and queries are synthetic and few. The similarity ranges of correct and unrelated results overlap, so an unrelated record can appear for a question with no saved answer.
- **Not checked by hand.** Saving task history from the panel was not exercised by clicking through a task. Both the summary function and the store write are tested.
- **Ranking statistics.** BM25 weights use term statistics from the whole file. Other scopes and owners can slightly change result order, but never appear in results.
- **Storage remnants.** Secure delete overwrites SQLite pages. The rollback journal is deleted after each commit and is not overwritten. SSD wear levelling, backups and Windows file history may keep earlier copies. Ollama keeps the model loaded for five minutes after use and may keep its own logs.
- **Readers.** Only the CLI reads memory. The desktop assistant, voice panel and model prompts do not use it yet. Credential detection uses patterns and can miss secrets written in other forms.

See [ADR 013](../decisions/ADR-013.md).
