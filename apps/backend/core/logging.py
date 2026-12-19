import errno
import json
import logging
from datetime import UTC, datetime

_APPLICATION = {
    "application_startup",
    "application_shutdown",
    "request_failed",
    "foundation_checked",
    "control_verification_retry",
    "task_started",
    "step_proposed",
    "step_approved",
    "step_verified",
    "task_completed",
    "task_cancelled",
    "task_interrupted",
    "task_expired",
    "task_failed",
    "browser_request_blocked",
    "realtime_interrupted",
    "memory_recorded",
    "memory_forgotten",
    "memory_purged",
    "tool_declined",
    "tool_denied",
    "tool_applied",
    "connector_called",
    "connector_request_refused",
    "automation_started",
    "automation_stopped",
    "automation_paused",
    "automation_resumed",
    "automation_job_added",
    "automation_job_cancelled",
    "automation_grant_revoked",
    "automation_grant_restored",
    "automation_runs_interrupted",
    "automation_run_done",
    "automation_run_failed",
    "automation_run_denied",
    "automation_run_cancelled",
    "app_registered",
    "app_removed",
    "app_task_started",
    "app_task_finished",
    "app_step_proposed",
    "app_step_applied",
    "app_step_declined",
    "app_step_refused",
    "emergency_stop_triggered",
    "emergency_stop_cleared",
    "release_verified",
    "release_verify_failed",
    "data_prepared",
    "data_backed_up",
    "data_too_new",
    "data_restored",
}
_LEVELS = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
_SERVER = {
    "Started server process [%d]": "server_starting",
    "Uvicorn running on %s://%s:%d (Press CTRL+C to quit)": "server_started",
    "Uvicorn running on %s://[%s]:%d (Press CTRL+C to quit)": "server_started",
    "Application startup failed. Exiting.": "server_startup_failed",
    "Shutting down": "server_stopping",
    "Finished server process [%d]": "server_stopped",
}


def _category(record: logging.LogRecord) -> str:
    # Match only known templates from the locked server, never formatted text.
    message = record.msg
    if record.name == "jarvis" and type(message) is str and message in _APPLICATION:
        return message
    if record.name == "uvicorn.error":
        if isinstance(message, OSError) and message.errno in {
            errno.EADDRINUSE,
            errno.EADDRNOTAVAIL,
            10048,
            10049,
        }:
            return "server_bind_failed"
        if type(message) is str and message in _SERVER:
            return _SERVER[message]
    return "server_error" if record.levelno >= logging.ERROR else "server_event"


class EventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Never serialize server arguments, exception text or request targets.
        return json.dumps(
            {
                "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "level": _LEVELS.get(record.levelno, "OTHER"),
                "event": _category(record),
            }
        )


class SafeHandler(logging.StreamHandler):
    def handleError(self, record: logging.LogRecord) -> None:
        # The standard fallback dumps the raw message, args and stack to stderr.
        # Drop a failed write without retrying a broken sink or recursing.
        return


def configure_logging(level: str) -> None:
    handler = SafeHandler()
    handler.setFormatter(EventFormatter())
    for name in ("jarvis", "uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.setLevel(level)
        logger.propagate = False
