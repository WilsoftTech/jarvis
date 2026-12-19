"""Approved MCP connectors over stdio. Standard library only.

Only servers listed in the operator's registry can start, only their listed tools are
visible, and every call needs a one-time approval bound to the exact arguments. Workspace
content is sent only as an explicit attachment to a tool whose scope is `workspace_text`.
Server requests such as sampling, roots and elicitation are refused. Tool output is
untrusted text. Servers start without a shell and with a minimal environment.
"""

import hashlib
import json
import logging
import os
import queue
import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from typing import Self

from ..version import VERSION
from .policy import Approver, Operation, OutOfScope, ToolGate, Unsupported
from .workspace import Workspace, sha256

PROTOCOL = "2025-06-18"
SUPPORTED = {"2025-06-18", "2025-03-26", "2024-11-05"}
MAX_REGISTRY = 64 * 1024
MAX_LINE = 1024 * 1024
MAX_ARGUMENTS = 64 * 1024
MAX_ATTACHMENT = 256 * 1024
MAX_RESULT = 64 * 1024
MAX_TOOLS = 100
REQUEST_SECONDS = 20
SCOPES = {"none", "workspace_text"}
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_TOOL = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_ENVIRONMENT = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH"}
log = logging.getLogger("jarvis")


class ConnectorError(Exception):
    """The connector failed or broke protocol. The message is safe to show."""


@dataclass(frozen=True)
class Spec:
    name: str
    command: tuple[str, ...]
    tools: dict[str, str] = field(hash=False)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict = field(repr=False, hash=False)
    receives: str


@dataclass(frozen=True)
class Result:
    text: str = field(repr=False)
    is_error: bool


def load_registry(path: Path) -> dict[str, Spec]:
    """Read the operator's approved connectors. Unknown or unsafe entries stop loading."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return {}
    except OSError:
        raise ConnectorError("Cannot read the connector registry") from None
    if len(raw) > MAX_REGISTRY:
        raise ConnectorError("The connector registry is too large")
    try:
        document = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ConnectorError("The connector registry is not valid JSON") from None
    if type(document) is not dict or set(document) != {"version", "connectors"}:
        raise ConnectorError("The registry needs version and connectors")
    if document["version"] != 1 or type(document["connectors"]) is not dict:
        raise ConnectorError("Unsupported registry version")
    specs = {}
    for name, entry in document["connectors"].items():
        if (
            not _NAME.fullmatch(name)
            or type(entry) is not dict
            or set(entry)
            != {
                "command",
                "tools",
            }
        ):
            raise ConnectorError("Each connector needs a lowercase name, command and tools")
        command = entry["command"]
        if (
            type(command) is not list
            or not 1 <= len(command) <= 16
            or any(type(part) is not str or not 1 <= len(part) <= 1024 for part in command)
            or any(not part.isprintable() for part in command)
        ):
            raise ConnectorError(f"Connector {name} has an invalid command")
        program = Path(command[0])
        if not program.is_absolute() or program.suffix.lower() != ".exe" or not program.is_file():
            raise ConnectorError(f"Connector {name} must start an existing .exe by absolute path")
        tools = entry["tools"]
        if type(tools) is not dict or not 1 <= len(tools) <= MAX_TOOLS:
            raise ConnectorError(f"Connector {name} needs 1 to {MAX_TOOLS} approved tools")
        approved = {}
        for tool, rule in tools.items():
            if (
                not _TOOL.fullmatch(tool)
                or type(rule) is not dict
                or set(rule) != {"receives"}
                or rule["receives"] not in SCOPES
            ):
                raise ConnectorError(f"Connector {name} has an invalid tool rule")
            approved[tool] = rule["receives"]
        specs[name] = Spec(name, tuple(command), approved)
    return specs


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _check_arguments(arguments: object, schema: dict) -> None:
    if type(arguments) is not dict:
        raise Unsupported("Tool arguments must be a JSON object")
    if len(_canonical(arguments)) > MAX_ARGUMENTS:
        raise Unsupported("Tool arguments are too large")
    properties = schema.get("properties") if type(schema) is dict else None
    if type(properties) is dict:
        if schema.get("additionalProperties") is False:
            unknown = set(arguments) - set(properties)
            if unknown:
                raise Unsupported("The tool does not accept one of those arguments")
        required = schema.get("required", [])
        if type(required) is list and any(key not in arguments for key in required):
            raise Unsupported("A required tool argument is missing")
        types = {"string": str, "boolean": bool, "integer": int, "number": (int, float)}
        for key, value in arguments.items():
            rule = properties.get(key)
            expected = types.get(rule.get("type")) if type(rule) is dict else None
            if expected is not None and (
                not isinstance(value, expected)
                or (rule.get("type") in ("integer", "number") and type(value) is bool)
            ):
                raise Unsupported("A tool argument has the wrong type")


class Connector:
    """One running server. Use as a context manager so the process always ends."""

    def __init__(self, spec: Spec, gate: ToolGate, *, app_version: str = VERSION) -> None:
        self.spec = spec
        self.gate = gate
        self.app_version = app_version
        self._process: subprocess.Popen | None = None
        self._messages: queue.Queue = queue.Queue()
        self._next = 0
        self._tools: dict[str, Tool] | None = None
        self._reader: threading.Thread | None = None
        self.refused_requests = 0

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def start(self) -> None:
        environment = {
            key: value for key, value in os.environ.items() if key.upper() in _ENVIRONMENT
        }
        try:
            self._process = subprocess.Popen(
                list(self.spec.command),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=environment,
                cwd=Path(self.spec.command[0]).parent,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            raise ConnectorError("The connector could not start") from None
        self._reader = threading.Thread(target=self._read, args=(self._process,), daemon=True)
        self._reader.start()
        try:
            result = self._request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "jarvis", "version": self.app_version},
                },
            )
            if type(result) is not dict or result.get("protocolVersion") not in SUPPORTED:
                raise ConnectorError("The connector uses an unsupported protocol version")
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait(timeout=3)
        if self._reader is not None:
            self._reader.join(timeout=3)
        if process.stdout:
            process.stdout.close()

    def _read(self, process: subprocess.Popen) -> None:
        assert process.stdout is not None
        while True:
            line = process.stdout.readline(MAX_LINE + 1)
            if not line:
                self._messages.put(None)
                return
            if len(line) > MAX_LINE:
                self._messages.put(ConnectorError("The connector sent an oversized message"))
                return
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self._messages.put(ConnectorError("The connector sent malformed JSON"))
                return
            self._messages.put(message)

    def _send(self, message: dict) -> None:
        process = self._process
        if process is None or process.stdin is None:
            raise ConnectorError("The connector is not running")
        try:
            process.stdin.write(_canonical(message).encode("ascii") + b"\n")
            process.stdin.flush()
        except OSError:
            raise ConnectorError("The connector stopped") from None

    def _request(self, method: str, params: dict) -> object:
        self._next += 1
        identifier = self._next
        self._send({"jsonrpc": "2.0", "id": identifier, "method": method, "params": params})
        deadline = monotonic() + REQUEST_SECONDS
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                self.close()
                raise ConnectorError("The connector did not answer in time")
            try:
                message = self._messages.get(timeout=remaining)
            except queue.Empty:
                continue
            if message is None:
                raise ConnectorError("The connector stopped")
            if isinstance(message, ConnectorError):
                self.close()
                raise message
            if type(message) is not dict:
                continue
            if "method" in message:
                if "id" in message:
                    # Sampling, roots and elicitation would let a server reach the model,
                    # files or the operator. None are offered.
                    self.refused_requests += 1
                    log.info("connector_request_refused")
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": message["id"],
                            "error": {"code": -32601, "message": "Not supported"},
                        }
                    )
                continue
            if message.get("id") != identifier:
                continue
            if "error" in message:
                raise ConnectorError("The connector returned an error")
            return message.get("result")

    def tools(self) -> dict[str, Tool]:
        """Approved tools the server actually offers. Descriptions are untrusted."""
        if self._tools is not None:
            return self._tools
        offered: dict[str, dict] = {}
        cursor = None
        for _ in range(10):
            result = self._request("tools/list", {"cursor": cursor} if cursor else {})
            if type(result) is not dict or type(result.get("tools")) is not list:
                raise ConnectorError("The connector sent an invalid tool list")
            for item in result["tools"]:
                if type(item) is dict and type(item.get("name")) is str:
                    offered[item["name"]] = item
                if len(offered) > MAX_TOOLS * 5:
                    raise ConnectorError("The connector offers too many tools")
            cursor = result.get("nextCursor")
            if type(cursor) is not str or not cursor:
                break
        self._tools = {}
        for name, receives in self.spec.tools.items():
            item = offered.get(name)
            if item is None:
                continue
            description = item.get("description")
            schema = item.get("inputSchema")
            self._tools[name] = Tool(
                name,
                (description if type(description) is str else "")[:500],
                schema if type(schema) is dict else {},
                receives,
            )
        return self._tools

    def call(
        self,
        tool: str,
        arguments: dict,
        approve: Approver,
        *,
        attach: tuple[str, Workspace, str] | None = None,
    ) -> Result:
        """Call one approved tool. `attach` names an argument, workspace and file to send."""
        approved = self.tools().get(tool) if type(tool) is str else None
        if approved is None:
            log.info("tool_denied")
            raise OutOfScope("That tool is not approved for this connector")
        if attach is not None and approved.receives != "workspace_text":
            log.info("tool_denied")
            raise OutOfScope("This tool is not approved to receive workspace content")
        if type(arguments) is not dict:
            raise Unsupported("Tool arguments must be a JSON object")
        arguments = json.loads(_canonical(arguments))
        attachment = None
        if attach is not None:
            field_name, workspace, relative = attach
            if type(field_name) is not str or not _TOOL.fullmatch(field_name):
                raise Unsupported("Name the argument that receives the file")
            if field_name in arguments:
                raise Unsupported("The attachment argument is already set")
            text = workspace.read_text(relative)
            if len(text.encode("utf-8")) > MAX_ATTACHMENT:
                raise Unsupported("Attachments are limited to 256 KiB of text")
            _, name = workspace.resolve(relative)
            attachment = (field_name, workspace, relative, name, text)
            arguments[field_name] = text
        _check_arguments(arguments, approved.schema)
        command_digest = hashlib.sha256(_canonical(list(self.spec.command)).encode()).hexdigest()
        schema_digest = hashlib.sha256(
            _canonical([approved.description, approved.schema]).encode()
        ).hexdigest()
        arguments_digest = hashlib.sha256(_canonical(arguments).encode()).hexdigest()

        def binding() -> dict:
            sent = None
            if attachment is not None:
                field_name, workspace, relative, _, _ = attachment
                current = workspace.read_text(relative)
                sent = {
                    "argument": field_name,
                    "path": attachment[3],
                    "sha256": sha256(current.encode("utf-8")),
                    "characters": len(current),
                }
            return {
                "operation": "call",
                "connector": self.spec.name,
                "command": command_digest,
                "tool": tool,
                "schema": schema_digest,
                "arguments": arguments_digest,
                "attachment": sent,
            }

        shown = {
            key: (f"<{len(value):,} characters from {attachment[3]}>" if attachment and key == attachment[0] else value)
            for key, value in arguments.items()
        }  # fmt: skip
        preview = json.dumps(shown, indent=2, ensure_ascii=False)[:2000]
        summary = f"Call {self.spec.name}.{tool}. The server may act outside JARVIS."
        if attachment is not None:
            summary += (
                f" Sends {len(attachment[4]):,} characters of {attachment[3]} to this connector."
            )

        def effect() -> Result:
            if attachment is not None and sha256(attachment[4].encode("utf-8")) != sha256(
                attachment[1].read_text(attachment[2]).encode("utf-8")
            ):
                raise OutOfScope("The attached file changed after review")
            result = self._request("tools/call", {"name": tool, "arguments": arguments})
            if type(result) is not dict or type(result.get("content")) is not list:
                raise ConnectorError("The connector sent an invalid result")
            pieces = [
                item["text"]
                for item in result["content"]
                if type(item) is dict
                and item.get("type") == "text"
                and type(item.get("text")) is str
            ]
            text = "\n".join(pieces)
            if len(text) > MAX_RESULT:
                text = text[:MAX_RESULT] + "\n... result truncated"
            log.info("connector_called")
            return Result(text, result.get("isError") is True)

        return self.gate.authorize(Operation.CALL, binding, summary, preview, approve, effect)
