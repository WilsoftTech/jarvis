"""Operator commands for professional tools. Every change is reviewed in this terminal."""

import argparse
import json
import sys
from pathlib import Path

from .. import emergency
from ..control.gate import Denied
from ..core.config import DEFAULT_FILE
from ..core.logging import configure_logging
from . import coding, office, pdf
from .connectors import Connector, ConnectorError, load_registry
from .policy import Declined, OutOfScope, Review, ToolGate, Unsupported
from .workspace import Workspace

DEFAULT_REGISTRY = DEFAULT_FILE.parent / "data" / "connectors.json"


def terminal_approval(review: Review) -> bool:
    """Approval needs a person at an interactive terminal. Piped input never approves."""
    print(f"\nReview · {review.operation.value}\n{review.summary}")
    if review.preview:
        print(review.preview.rstrip())
    if not sys.stdin.isatty():
        print("Approval needs an interactive terminal. Nothing changed.")
        return False
    try:
        answer = input("Type APPLY within 30 seconds to approve, anything else declines: ")
    except EOFError:
        return False
    return answer.strip() == "APPLY"


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python -m apps.backend.tools",
        description="Work on files in one approved folder and call approved connectors.",
    )
    root.add_argument("--workspace", type=Path, help="The only folder these commands can use")
    root.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY, help=argparse.SUPPRESS)
    root.add_argument("--emergency", type=Path, default=None, help=argparse.SUPPRESS)
    commands = root.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str, *arguments: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help_text)
        for argument in arguments:
            command.add_argument(argument)
        return command

    add("ls", "List a folder").add_argument("path", nargs="?", default=".")
    add("read", "Show a UTF-8 text file", "path")
    add("copy", "Copy a file within the workspace", "source", "target")
    add("delete", "Delete a file, keeping a backup for undo", "path")
    add("history", "Show recent changes")
    add("undo", "Reverse one change", "change")
    add("xlsx-read", "Show cell values", "path").add_argument("--sheet")
    cell = add("xlsx-set", "Set one cell", "path", "cell", "value")
    cell.add_argument("--sheet")
    cell.add_argument("--number", action="store_true", help="Store the value as a number")
    add("docx-read", "Show paragraphs", "path")
    add("docx-replace", "Replace text that appears once", "path", "old", "new")
    add("docx-append", "Add a paragraph at the end", "path", "text")
    add("pdf-text", "Extract PDF text", "path").add_argument(
        "--save", metavar="TXT", help="Also save the text to a workspace file, with approval"
    )
    search = add("search", "Find text in workspace files", "query")
    search.add_argument("--match-case", action="store_true")
    edit = add("replace", "Replace code that appears once in a file", "path")
    edit.add_argument("--old", required=True)
    edit.add_argument("--new", required=True)
    git = add("git", "Read-only Git status, diff or log", "action")
    git.add_argument("path", nargs="?")
    add("connectors", "List approved connectors")
    add("mcp-tools", "List a connector's approved tools", "connector")
    call = add("mcp-call", "Call an approved connector tool", "connector", "tool")
    call.add_argument("--args", default="{}", help="JSON object of arguments")
    call.add_argument("--attach", metavar="ARGUMENT=PATH", help="Send a workspace text file")
    return root


def _workspace(options: argparse.Namespace, gate: ToolGate) -> Workspace:
    if options.workspace is None:
        raise OutOfScope("Choose a folder with --workspace")
    return Workspace(options.workspace, gate)


def run(arguments: list[str] | None = None, approve=terminal_approval) -> int:
    options = parser().parse_args(arguments)
    configure_logging("WARNING")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    gate = ToolGate()
    live: list[Connector] = []

    def halt() -> None:
        for connector in live:
            connector.close()

    watch = emergency.SharedStop(gate.stopped, options.emergency, on_stop=halt)
    try:
        watch.start()
    except emergency.EmergencyActive:
        print(emergency.MESSAGE, file=sys.stderr)
        return emergency.EXIT_STOPPED
    try:
        return _run(options, gate, approve, live)
    finally:
        watch.close()


def _run(options: argparse.Namespace, gate: ToolGate, approve, live: list) -> int:
    try:
        command = options.command
        if command in ("connectors", "mcp-tools", "mcp-call"):
            return _connectors(options, gate, approve, live)
        workspace = _workspace(options, gate)
        if command == "ls":
            for entry in workspace.list(options.path):
                size = "" if entry.size is None else f"{entry.size:,} bytes"
                print(f"{entry.kind:<20} {entry.name}  {size}")
        elif command == "read":
            print(workspace.read_text(options.path))
        elif command == "copy":
            change = workspace.write(options.target, workspace.read_bytes(options.source), approve)
            print(f"Copied. Change {change.id}.")
        elif command == "delete":
            print(f"Deleted. Change {workspace.delete(options.path, approve).id}.")
        elif command == "history":
            for change in workspace.history():
                undone = f" reverses {change.reverses}" if change.reverses else ""
                print(f"{change.id}  {change.operation:<6} {change.path}{undone}")
        elif command == "undo":
            print(f"Undone. Change {workspace.undo(options.change, approve).id}.")
        elif command == "xlsx-read":
            cells = office.read_cells(workspace.read_bytes(options.path), options.sheet)
            for ref, value in cells.items():
                print(f"{ref}\t{value}")
        elif command == "xlsx-set":
            value: str | float = options.value
            if options.number:
                try:
                    value = float(options.value)
                except ValueError:
                    raise Unsupported("Enter a number") from None
            data = office.set_cell(
                workspace.read_bytes(options.path), options.cell, value, options.sheet
            )
            preview = f"{options.sheet or 'first sheet'}!{options.cell} = {value!r}"
            print(
                f"Saved. Change {workspace.write(options.path, data, approve, preview=preview).id}."
            )
        elif command == "docx-read":
            for index, paragraph in enumerate(
                office.paragraphs(workspace.read_bytes(options.path)), 1
            ):
                print(f"{index}\t{paragraph}")
        elif command == "docx-replace":
            data = office.replace_text(workspace.read_bytes(options.path), options.old, options.new)
            preview = f"- {options.old}\n+ {options.new}"
            print(
                f"Saved. Change {workspace.write(options.path, data, approve, preview=preview).id}."
            )
        elif command == "docx-append":
            data = office.append_paragraph(workspace.read_bytes(options.path), options.text)
            preview = f"+ {options.text}"
            print(
                f"Saved. Change {workspace.write(options.path, data, approve, preview=preview).id}."
            )
        elif command == "pdf-text":
            text = "\n\f".join(pdf.extract_text(workspace.read_bytes(options.path)))
            print(text)
            if options.save:
                change = workspace.write(options.save, text.encode("utf-8"), approve)
                print(f"Saved. Change {change.id}.")
        elif command == "search":
            for match in coding.search(
                workspace, options.query, ignore_case=not options.match_case
            ):
                print(f"{match.path}:{match.line}: {match.text}")
        elif command == "replace":
            change = coding.replace(workspace, options.path, options.old, options.new, approve)
            print(f"Saved. Change {change.id}.")
        elif command == "git":
            print(coding.git(workspace, options.action, options.path), end="")
    except Declined:
        print("Declined. Nothing changed.", file=sys.stderr)
        return 4
    except OutOfScope as exc:
        print(f"Denied: {exc}" if str(exc) else "Denied.", file=sys.stderr)
        return 3
    except Denied:
        if gate.stopped.is_set():
            print(emergency.MESSAGE, file=sys.stderr)
            return emergency.EXIT_STOPPED
        print("The review expired or its target changed. Nothing changed.", file=sys.stderr)
        return 4
    except Unsupported as exc:
        print(exc, file=sys.stderr)
        return 2
    except ConnectorError as exc:
        if gate.stopped.is_set():
            print(emergency.MESSAGE, file=sys.stderr)
            return emergency.EXIT_STOPPED
        print(exc, file=sys.stderr)
        return 1
    except OSError:
        print("The file operation failed.", file=sys.stderr)
        return 1
    return 0


def _connectors(options: argparse.Namespace, gate: ToolGate, approve, live: list) -> int:
    registry = load_registry(options.registry)
    if options.command == "connectors":
        for spec in registry.values():
            tools = ", ".join(f"{name} ({scope})" for name, scope in spec.tools.items())
            print(f"{spec.name}: {tools}")
        if not registry:
            print("No connectors are approved.")
        return 0
    spec = registry.get(options.connector)
    if spec is None:
        raise OutOfScope("That connector is not approved")
    with Connector(spec, gate) as connector:
        live.append(connector)
        if gate.stopped.is_set():
            raise Denied
        if options.command == "mcp-tools":
            for tool in connector.tools().values():
                print(f"{tool.name} [{tool.receives}] {tool.description}")
            return 0
        try:
            arguments = json.loads(options.args)
        except ValueError:
            raise Unsupported("--args must be a JSON object") from None
        attach = None
        if options.attach:
            argument, separator, path = options.attach.partition("=")
            if not separator:
                raise Unsupported("Use --attach ARGUMENT=PATH")
            attach = (argument, _workspace(options, gate), path)
        result = connector.call(options.tool, arguments, approve, attach=attach)
    print(("Tool reported an error:\n" if result.is_error else "") + result.text)
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
