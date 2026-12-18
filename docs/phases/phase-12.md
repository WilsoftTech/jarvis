# Phase 12 · Professional tools

**Implementation · 100% complete** for operator-driven work on Excel, Word, PDF and code files in one approved folder, reversible file operations, read-only Git, and approved MCP connectors over stdio.

## Workspace

`apps/backend/tools/workspace.py` limits every file operation to one folder that the operator names with `--workspace`. Drive roots, the user profile and its parents, and Windows, Program Files and ProgramData folders are refused as workspaces.

- **Paths.** Only relative paths are accepted. Parent references, drive letters, UNC and device paths, alternate data streams, reserved names such as `CON`, trailing dots and spaces, links and junctions are refused. The resolved path must equal its own name, which also refuses 8.3 short-name aliases. Hard-linked files are refused because they may alias content outside the folder.
- **Protected folders.** `.jarvis-tools` holds backups and the journal and cannot be read or written by tool commands. Nothing can be written inside `.git`, so a change cannot plant hooks or configuration.
- **Reversible changes.** Writes, copies and deletes keep the previous bytes in `.jarvis-tools/undo`. Each change is recorded in `.jarvis-tools/journal.jsonl` with old and new SHA-256 hashes. `undo` restores the earlier state only if the file still matches the change's result, so it never overwrites later edits. Files are replaced atomically through a temporary file in the same folder.
- **Limits.** Files up to 10 MiB, folder listings of 500 entries and searches over 5,000 files.

## Approval

Every write, delete, undo and connector call goes through `ToolGate` in `apps/backend/tools/policy.py`. The review shows a summary and a preview, such as a unified diff, cell change or connector arguments. It carries a digest of the operation, path, current and new hashes, tool, argument hash and attachment hash.

The operator has 30 seconds to approve. Just before dispatch, the binding is rebuilt from the files as they are now. Any difference, an expired review, a second use or the stop latch denies the change. A declined or failed approval changes nothing. In the CLI, approval requires typing `APPLY` at an interactive terminal. Piped input never approves.

## Documents

| Format | Read | Change | Implementation |
|---|---|---|---|
| Excel `.xlsx` | Cell values per sheet. Formulas show their cached value | Set one constant cell to text or a number | Standard library |
| Word `.docx` | Paragraph text | Replace text that appears once within a single formatting run. Append a paragraph | Standard library |
| PDF | Text per page | Save extracted text to a new file | `pypdf` in a worker process |

Office files are read from memory and never extracted. Packages are limited to 2,000 parts, 25 MiB per part, 60 MiB in total and a compression ratio of 200. Encrypted parts, invalid part names and XML with a DOCTYPE or entity are refused. An edit replaces only the bytes of one cell, text node or new paragraph, copies every other part unchanged and reads the result back to confirm the change. Formula cells and merged ranges are not edited. New text cells use inline strings.

PDFs are parsed by `python -m apps.backend.tools.pdf` in a separate process that reads bytes on stdin and is killed after 30 seconds. Encrypted PDFs, more than 200 pages and more than 2 million characters are refused. Scanned pages without a text layer return no text.

## Coding

- `search` finds literal text in UTF-8 files up to 1 MiB, skipping `.git`, `node_modules`, `.venv`, build folders and binary files.
- `replace` changes text that appears exactly once in a file. It preserves the byte order mark and CRLF line endings and shows a unified diff for approval.
- `git status`, `git diff` and `git log` run with a fixed argument list and no shell. The workspace must be the root of a repository with a real `.git` folder. Parent repositories, linked worktrees, fsmonitor, external diff programs, text conversion, pagers and hooks are disabled. Git still reads the repository's own configuration, including clean filters during status. Use only repositories you trust.

No build, test or interpreter command is run.

## Connectors

Approved connectors are listed by the operator in `data/connectors.json`, which Git ignores. There is no default registry.

```json
{
  "version": 1,
  "connectors": {
    "notes": {
      "command": ["C:\\Tools\\notes-mcp\\notes-mcp.exe", "--stdio"],
      "tools": {
        "search_notes": {"receives": "none"},
        "save_note": {"receives": "workspace_text"}
      }
    }
  }
}
```

- **Start.** The first command element must be an existing `.exe` named by absolute path. No shell or batch file is used. The server gets only `SYSTEMROOT`, `WINDIR`, `TEMP`, `TMP` and `PATH`, so JARVIS settings and tokens are not inherited.
- **Tools.** Only tools in the registry that the server also offers are visible or callable. Descriptions and results are untrusted text. Results are limited to 64 KiB.
- **Calls.** Arguments are checked against the tool's declared required fields, types and unknown fields. Each call needs approval bound to the connector, command, tool, tool schema and argument hash.
- **Transfers.** Workspace content leaves JARVIS only through `--attach ARGUMENT=PATH` to a tool whose scope is `workspace_text`. The review states the file and size. A change to the file after review denies the call.
- **Server requests.** Sampling, roots, elicitation and any other server request are refused, so a server cannot reach the model, the files or the operator.

The protocol is MCP over stdio, versions 2025-06-18, 2025-03-26 and 2024-11-05. HTTP transports are not supported.

## Using the tools

```powershell
$w = "C:\Users\<you>\Documents\Project"
uv run --locked python -B -m apps.backend.tools --workspace $w ls
uv run --locked python -B -m apps.backend.tools --workspace $w xlsx-read budget.xlsx
uv run --locked python -B -m apps.backend.tools --workspace $w xlsx-set budget.xlsx B4 1300 --number
uv run --locked python -B -m apps.backend.tools --workspace $w docx-replace report.docx "draft" "final"
uv run --locked --extra documents python -B -m apps.backend.tools --workspace $w pdf-text invoice.pdf --save invoice.txt
uv run --locked python -B -m apps.backend.tools --workspace $w replace src\app.py --old "LIMIT = 10" --new "LIMIT = 25"
uv run --locked python -B -m apps.backend.tools --workspace $w git diff
uv run --locked python -B -m apps.backend.tools --workspace $w history
uv run --locked python -B -m apps.backend.tools --workspace $w undo <change>
uv run --locked python -B -m apps.backend.tools --workspace $w mcp-call notes save_note --args '{\"title\": \"Q3\"}' --attach body=notes.txt
```

Exit codes: 0 done, 1 file or connector failure, 2 unsupported input, 3 denied as out of scope, 4 declined, expired or changed during review.

## Verification

```powershell
uv sync --locked --inexact --extra backend --extra browser --extra documents
uv run --locked --extra backend --extra browser --extra documents pytest -q -W error
uv run --locked --extra documents python -B -m scripts.test_tools
```

The acceptance script builds Excel, Word, PDF and code fixtures in a temporary folder and uses a scripted approver. On 18 December 2026 it passed these checks:

- Two Excel cell edits, then undo of both, left the workbook byte-identical to the original.
- A Word replacement and appended paragraph, then undo, left the document byte-identical.
- PDF text was extracted from two pages, saved and removed again by undo.
- Code search found both uses. The replacement appeared in `git diff`, and after undo `git status` was clean.
- A deleted file was restored from its backup.
- Parent, absolute, junction, hard-link, alternate-stream, state-folder and `.git` paths and the profile folder were denied.
- A declined edit, an edit whose file changed during review and an expired review left the files unchanged.
- An unapproved tool, an attachment to a tool without transfer scope, a declined transfer, an attachment from outside the workspace and a wrongly typed argument never reached the fixture server. Approved calls arrived, and its sampling request was refused.
- No temporary files remained.

Offline tests cover these paths and more: refused roots, 20 refused path forms, junctions, hard links and 8.3 aliases on Windows, review binding, expiry and the stop latch, workbook and document edits that leave other parts byte-identical, hostile packages, the PDF worker deadline, CRLF and byte-order-mark preservation, Git with a repository-configured external diff, connector pagination, timeouts, malformed servers, the minimal environment, registry validation and the CLI. The Git test first proves that plain Git runs the configured external diff program, then proves that JARVIS does not.

**Office check.** The edited fixtures were opened read-only in the installed Microsoft Excel and Word through COM automation. Excel opened the edited workbook without repair and showed all five new values. It recalculated the dependent `SUM` from 1550.5 to 1650.5, and the merged range was intact. Word showed the replaced text and the appended paragraph.

## Limitations

- **Operator driven.** The model and planner do not call these tools yet. Commands come from the operator's terminal.
- **Narrow edits.** Excel edits set constant cells only. They do not edit formulas, merged cells, table definitions or styles, and new cells use default formatting. Word edits do not span formatting runs and append unstyled paragraphs. PDF support is text extraction only, without OCR or layout.
- **Trust in connectors.** An approved MCP server runs with the operator's rights and can reach files and networks on its own. Approval controls what JARVIS sends, not what the server does. Only stdio servers are supported.
- **Repository configuration.** Git honours the repository's own filters and configuration other than those disabled above.
- **Checks and effects are separate calls.** A local process can change a file between the final check and the write. Undo will then refuse to overwrite the newer content.
- **Retention.** Backups of overwritten and deleted files stay in `.jarvis-tools` until the operator deletes that folder. They are not encrypted.
- **Worker limits.** The PDF worker has a time limit but no memory limit.

See [ADR 014](../decisions/ADR-014.md).
