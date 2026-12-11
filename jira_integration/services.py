import importlib
import logging
import re
import sys
from io import BytesIO
from pathlib import Path
from typing import Any

# ==============================================================================
# Direct-Execution Path & Package Setup
# When running `python jira_integration/services.py` directly, Python sets
# sys.path[0] to `jira_integration/` instead of the project root, and sets
# `__package__` to `None`. These lines allow both `python jira_integration/services.py`
# and `python -m jira_integration.services` (or Django imports) to work cleanly.
# ==============================================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if __package__ in (None, ""):
    __package__ = "jira_integration"
    sys.modules.setdefault(__package__, importlib.import_module(__package__))

from jira import JIRA
from jira.exceptions import JIRAError

from config_parser import Jira as JiraConfig
from .exception import (
    InvalidJiraTicketError,
    JiraAPIError,
    JiraAuthenticationError,
    JiraIntegrationError,
    JiraTicketNotFoundError,
)

logger = logging.getLogger(__name__)

# Standard Jira issue key format: uppercase project key + hyphen + issue number (e.g., "SE-12")
_TICKET_ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]+-\d+$")

# ADF (Atlassian Document Format) node types that should start on a new line
_BLOCK_BREAK_TYPES = frozenset({"paragraph", "heading", "listItem", "blockquote", "codeBlock"})


def _configure_standalone_logging(level: int = logging.INFO) -> None:
    """Attach a readable console formatter when running this module directly."""
    root_logger = logging.getLogger()
    if root_logger.handlers:
        root_logger.setLevel(level)
        return

    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)
    root_logger.setLevel(level)


def _escape_cell(value: Any) -> str:
    """Flatten lists/dicts cleanly and escape pipe characters so table columns stay aligned."""
    if value is None:
        text = ""
    elif isinstance(value, (list, tuple)):
        text = " -> ".join(str(item).strip() for item in value if str(item).strip())
    elif isinstance(value, dict):
        text = ", ".join(f"{k}: {v}" for k, v in value.items())
    else:
        text = str(value)

    # Replace newlines with spaces so each table row stays on one Jira table line
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned.replace("|", "&#124;")


class JiraTableFormatter:
    """Converts structured Python dicts into a Jira table comment string."""

    @classmethod
    def format_comment(cls, payload: dict[str, Any]) -> str:
        """
        Accepts a dict and renders a Jira table comment.

        Supported dict shapes:
1. {"headers": [...], "rows": [[...], ...], "title": "Optional title"}
2. {"test_cases": [{"id": "TC-1", ...}, ...], "title": "Optional title"}
3. Flat single-row dict: {"Field": "Value", ...} -> rendered as a 2-column table
        """
        if not isinstance(payload, dict) or not payload:
            raise ValueError("Comment payload must be a non-empty dict.")

        title = str(payload.get("title") or payload.get("heading") or "DART Test Cases").strip()
        lines: list[str] = [f"h3. {_escape_cell(title)}"]

        # Case 1: Explicit headers + rows
        if isinstance(payload.get("headers"), list) and isinstance(payload.get("rows"), list):
            headers = [_escape_cell(h) for h in payload["headers"]]
            if not headers:
                raise ValueError("'headers' list cannot be empty.")
            lines.append("||" + "||".join(headers) + "||")
            for row in payload["rows"]:
                cells = [_escape_cell(c) for c in (row if isinstance(row, (list, tuple)) else [row])]
                # Pad or trim to match header count
                if len(cells) < len(headers):
                    cells.extend([""] * (len(headers) - len(cells)))
                elif len(cells) > len(headers):
                    cells = cells[: len(headers)]
                lines.append("|" + "|".join(cells) + "|")
            return "\n".join(lines)

        # Case 2: List of row dicts under "test_cases" or "items" or "rows"
        records = None
        for key in ("test_cases", "items", "rows"):
            if isinstance(payload.get(key), list) and payload[key] and isinstance(payload[key][0], dict):
                records = payload[key]
                break

        if records is not None:
            # Preserve column order across all record dicts
            headers_raw: list[str] = []
            seen: set[str] = set()
            for rec in records:
                for k in rec.keys():
                    if k not in seen:
                        seen.add(k)
                        headers_raw.append(str(k))

            header_row = "||" + "||".join(_escape_cell(h.replace("_", " ").title()) for h in headers_raw) + "||"
            lines.append(header_row)

            for rec in records:
                row_cells = [_escape_cell(rec.get(col, "")) for col in headers_raw]
                lines.append("|" + "|".join(row_cells) + "|")
            return "\n".join(lines)

        # Case 3: Single flat dict -> render key/value table (excluding 'title'/'heading')
        kv_items = [
            (k, v) for k, v in payload.items() if k not in {"title", "heading"}
        ]
        if not kv_items:
            raise ValueError("Dict contains no table fields to render.")

        lines.append("||Field||Details||")
        for k, v in kv_items:
            lines.append(f"|{_escape_cell(str(k).replace('_', ' ').title())}|{_escape_cell(v)}|")
        return "\n".join(lines)


class JiraClientFactory:
    """Builds authenticated JIRA client instances using values from config.ini."""

    def __init__(self, config: JiraConfig | None = None) -> None:
        self._config = config or JiraConfig()

    def create(self) -> JIRA:
        """Read Jira credentials from config.ini and return an authenticated JIRA client."""
        logger.debug("Reading Jira configuration from INI.")
        try:
            server = self._config.get_url().strip()
            email = self._config.get_email().strip()
            api_token = self._config.get_key().strip()
        except Exception as exc:
            logger.error("Failed reading Jira INI configuration: %s", exc)
            raise JiraAuthenticationError(f"Invalid Jira INI configuration: {exc}") from exc

        if not server or not email or not api_token:
            logger.error(
                "Incomplete Jira config (server_set=%s, email_set=%s, token_set=%s).",
                bool(server),
                bool(email),
                bool(api_token),
            )
            raise JiraAuthenticationError("Jira server URL, email, or API token is empty.")

        logger.info("Connecting to Jira server '%s' as '%s'.", server, email)
        try:
            client = JIRA(server=server, basic_auth=(email, api_token))
            logger.debug("JIRA client initialized for '%s'.", server)
            return client
        except JIRAError as exc:
            logger.error(
                "JIRA client initialization failed for '%s' (status=%s): %s",
                server,
                exc.status_code,
                exc.text or exc,
            )
            raise JiraAuthenticationError(
                f"Failed to initialize Jira client: {exc.text or exc}"
            ) from exc


class DescriptionExtractor:
    """Normalizes Jira descriptions (plain text, wiki markup, or ADF JSON) into plain text."""

    @classmethod
    def extract(cls, raw_description: Any) -> str:
        """Entry point to convert any supported Jira description format into a clean string."""
        if raw_description is None:
            logger.debug("Jira description is None; returning empty string.")
            return ""
        if isinstance(raw_description, str):
            return raw_description.strip()
        if isinstance(raw_description, list):
            parts = [cls.extract(item) for item in raw_description]
            return "\n".join(part for part in parts if part).strip()
        if isinstance(raw_description, dict):
            logger.debug("Extracting text from ADF description dict.")
            return cls._extract_adf_node(raw_description).strip()

        logger.debug("Converting unexpected description type '%s' to string.", type(raw_description).__name__)
        return str(raw_description).strip()

    @classmethod
    def _extract_adf_node(cls, node: dict[str, Any]) -> str:
        """Recursively extracts readable text from a single Atlassian Document Format node."""
        node_type = node.get("type", "")

        if node_type == "text":
            return str(node.get("text", ""))
        if node_type == "hardBreak":
            return "\n"
        if node_type == "mention":
            attrs = node.get("attrs") or {}
            return str(attrs.get("text") or attrs.get("displayName") or "")

        children = node.get("content") or []

        if node_type == "orderedList":
            items: list[str] = []
            for idx, item in enumerate(children, start=1):
                item_text = str(cls.extract(item)).strip()
                if item_text:
                    items.append(f"{idx}. {item_text}")
            return "\n".join(items)

        non_empty = [text for child in children if (text := cls.extract(child))]

        if not non_empty:
            return ""

        joiner = "\n" if node_type in _BLOCK_BREAK_TYPES else " "
        return joiner.join(non_empty)


class JiraIssueService:
    """Handles read and write operations (details, table comments, attachments) for Jira issues."""

    def __init__(self, client_factory: JiraClientFactory | None = None) -> None:
        self._client_factory = client_factory or JiraClientFactory()

    @staticmethod
    def normalize_ticket_id(jira_ticket_id: str) -> str:
        """Validate and normalize a Jira ticket ID (e.g., ' se-12 ' -> 'SE-12')."""
        if not isinstance(jira_ticket_id, str):
            logger.warning("Rejected non-string ticket ID of type '%s'.", type(jira_ticket_id).__name__)
            raise InvalidJiraTicketError("Jira ticket ID must be a string.")

        normalized = jira_ticket_id.strip().upper()
        if not normalized or not _TICKET_ID_PATTERN.match(normalized):
            logger.warning("Rejected malformed Jira ticket ID '%s'.", jira_ticket_id)
            raise InvalidJiraTicketError(
                f"Invalid Jira ticket ID '{jira_ticket_id}'. Expected format like 'PROJ-123'."
            )

        logger.debug("Normalized ticket ID '%s' -> '%s'.", jira_ticket_id, normalized)
        return normalized

    def get_jira_detail(self, jira_ticket_id: str) -> dict[str, str]:
        """Fetch a Jira ticket and return {'id': ..., 'title': ..., 'description': ...}."""
        logger.info("Fetching Jira details for ticket input '%s'.", jira_ticket_id)
        ticket_key = self.normalize_ticket_id(jira_ticket_id)
        client = self._client_factory.create()

        try:
            logger.debug("Requesting fields 'summary,description' for issue '%s'.", ticket_key)
            issue = client.issue(ticket_key, fields="summary,description")
        except JIRAError as exc:
            self._raise_mapped_error(ticket_key, exc)
        except JiraIntegrationError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error while fetching Jira issue '%s'.", ticket_key)
            raise JiraAPIError(f"Unexpected error while fetching '{ticket_key}': {exc}") from exc

        fields = getattr(issue, "fields", None)
        raw_title = getattr(fields, "summary", "") if fields is not None else ""
        raw_description = getattr(fields, "description", None) if fields is not None else None

        result = {
            "id": str(getattr(issue, "key", ticket_key)),
            "title": str(raw_title or "").strip(),
            "description": DescriptionExtractor.extract(raw_description),
        }
        logger.info(
            "Successfully fetched Jira issue '%s' (title_len=%d, desc_len=%d).",
            result["id"],
            len(result["title"]),
            len(result["description"]),
        )
        return result

    def post_comment_as_table(self, jira_ticket_id: str, comment_data: dict[str, Any]) -> str:
        """Format a dict as a Jira table and post it as a comment on the given ticket."""
        ticket_key = self.normalize_ticket_id(jira_ticket_id)
        if not isinstance(comment_data, dict):
            raise JiraAPIError("comment_data must be a dictionary to post as a table.")

        try:
            table_body = JiraTableFormatter.format_comment(comment_data)
        except ValueError as exc:
            logger.warning("Invalid comment_data for '%s': %s", ticket_key, exc)
            raise JiraAPIError(f"Invalid table data for '{ticket_key}': {exc}") from exc

        client = self._client_factory.create()
        logger.info("Posting table comment to Jira issue '%s'.", ticket_key)
        try:
            comment = client.add_comment(ticket_key, table_body)
            comment_id = str(getattr(comment, "id", ""))
            logger.info("Posted comment (id=%s) to Jira issue '%s'.", comment_id, ticket_key)
            return comment_id
        except JIRAError as exc:
            self._raise_mapped_error(ticket_key, exc)
        except JiraIntegrationError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error posting comment to Jira issue '%s'.", ticket_key)
            raise JiraAPIError(
                f"Unexpected error posting comment to '{ticket_key}': {exc}"
            ) from exc

    def add_as_attachment(self, jira_ticket_id: str, file_path: str | Path) -> str:
        """Attach a local file (by file path) to the given Jira ticket and return filename."""
        ticket_key = self.normalize_ticket_id(jira_ticket_id)
        if not isinstance(file_path, (str, Path)) or not str(file_path).strip():
            raise JiraAPIError("file_path must be a non-empty file path.")

        target_path = Path(file_path).expanduser().resolve()
        if not target_path.exists() or not target_path.is_file():
            logger.warning("Attachment file not found for '%s': %s", ticket_key, target_path)
            raise FileNotFoundError(f"Attachment file not found: {target_path}")

        client = self._client_factory.create()
        logger.info("Attaching file '%s' to Jira issue '%s'.", target_path.name, ticket_key)

        try:
            file_bytes = target_path.read_bytes()
            attachment = client.add_attachment(
                issue=ticket_key,
                attachment=BytesIO(file_bytes),
                filename=target_path.name,
            )
            uploaded_name = str(getattr(attachment, "filename", target_path.name))
            logger.info(
                "Attached '%s' (%d bytes) to Jira issue '%s'.",
                uploaded_name,
                len(file_bytes),
                ticket_key,
            )
            return uploaded_name
        except JIRAError as exc:
            self._raise_mapped_error(ticket_key, exc)
        except JiraIntegrationError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error attaching '%s' to '%s'.", target_path, ticket_key)
            raise JiraAPIError(
                f"Unexpected error attaching '{target_path.name}' to '{ticket_key}': {exc}"
            ) from exc

    @staticmethod
    def _raise_mapped_error(ticket_key: str, exc: JIRAError) -> None:
        """Translate low-level JIRAError HTTP statuses into explicit domain exceptions."""
        status = exc.status_code
        detail = exc.text or str(exc)

        if status == 404:
            logger.warning("Jira issue '%s' not found (HTTP 404).", ticket_key)
            raise JiraTicketNotFoundError(f"Jira ticket '{ticket_key}' was not found.") from exc
        if status in (401, 403):
            logger.error("Jira auth/permission error on '%s' (HTTP %s): %s", ticket_key, status, detail)
            raise JiraAuthenticationError(
                f"Authentication or permission error accessing '{ticket_key}': {detail}"
            ) from exc

        logger.error("Jira API error on '%s' (HTTP %s): %s", ticket_key, status, detail)
        raise JiraAPIError(
            f"Jira API error ({status}) for '{ticket_key}': {detail}"
        ) from exc


# Shared default service instance for simple module-level calls
_default_issue_service = JiraIssueService()


def get_jira_detail(jira_ticket_id: str) -> dict[str, str]:
    """Module-level helper returning {'id': ..., 'title': ..., 'description': ...}."""
    return _default_issue_service.get_jira_detail(jira_ticket_id)


def post_comment_as_table(jira_ticket_id: str, comment_data: dict[str, Any]) -> str:
    """Module-level helper to post a dict as a Jira table comment."""
    return _default_issue_service.post_comment_as_table(jira_ticket_id, comment_data)


def add_as_attachment(jira_ticket_id: str, file_path: str | Path) -> str:
    """Module-level helper to attach a local file path to a Jira ticket."""
    return _default_issue_service.add_as_attachment(jira_ticket_id, file_path)


if __name__ == "__main__":
    _configure_standalone_logging(logging.INFO)
    details = get_jira_detail("SE-12")
    print("Ticket Details:", details)