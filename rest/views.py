import logging

from google.genai import errors as genai_errors
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from agent.services import generate_dart_readme
from jira_integration.exception import (
    InvalidJiraTicketError,
    JiraAuthenticationError,
    JiraIntegrationError,
    JiraTicketNotFoundError,
)
from jira_integration.services import (
    add_as_attachment,
    get_jira_detail,
    post_comment_as_table,
)

from .serializers import (
    GenerateTestCasesRequestSerializer,
    JiraAttachmentRequestSerializer,
    JiraTableCommentRequestSerializer,
    JiraTicketRequestSerializer,
)

logger = logging.getLogger(__name__)


def _map_jira_exception(exc: JiraIntegrationError, ticket_id: str, action: str) -> Response:
    """Translate JiraIntegrationError subclasses into consistent DRF responses."""
    if isinstance(exc, InvalidJiraTicketError):
        logger.warning("Invalid ticket ID during %s for '%s': %s", action, ticket_id, exc)
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, JiraTicketNotFoundError):
        logger.warning("Jira ticket not found during %s for '%s': %s", action, ticket_id, exc)
        return Response({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    if isinstance(exc, JiraAuthenticationError):
        logger.error("Jira auth/permission error during %s for '%s': %s", action, ticket_id, exc)
        return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    logger.error("Jira integration error during %s for '%s': %s", action, ticket_id, exc)
    return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class JiraTicketDetailAPIView(APIView):
    """API #1: Fetch Jira ticket details (id, title, description) by ticket_id."""

    def post(self, request: Request) -> Response:
        serializer = JiraTicketRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket_id = serializer.validated_data["ticket_id"]
        logger.info("API request received to fetch Jira ticket '%s'.", ticket_id)

        try:
            detail = get_jira_detail(ticket_id)
            return Response(detail, status=status.HTTP_200_OK)
        except JiraIntegrationError as exc:
            return _map_jira_exception(exc, ticket_id, "ticket fetch")
        except Exception:
            logger.exception("Unexpected error fetching Jira ticket '%s'.", ticket_id)
            return Response(
                {"error": "Internal server error while fetching Jira ticket."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class GenerateTestCasesAPIView(APIView):
    """API #2: Generate reviewed README test cases via Gemini from Jira ticket details."""

    def post(self, request: Request) -> Response:
        serializer = GenerateTestCasesRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated = serializer.validated_data
        ticket_id = validated["id"]
        extra_instructions = validated.get("extra_instructions", "")
        jira_detail = {
            "id": ticket_id,
            "title": validated.get("title", ""),
            "description": validated.get("description", ""),
        }
        logger.info("API request received to generate test cases for '%s'.", ticket_id)

        try:
            readme_markdown = generate_dart_readme(
                jira_detail,
                extra_instructions=extra_instructions,
            )
            return Response(
                {
                    "id": ticket_id,
                    "readme": readme_markdown,
                },
                status=status.HTTP_200_OK,
            )
        except ValueError as exc:
            logger.warning("Validation error generating test cases for '%s': %s", ticket_id, exc)
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except FileNotFoundError as exc:
            logger.error("Prompt file missing during generation for '%s': %s", ticket_id, exc)
            return Response({"error": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except genai_errors.APIError as exc:
            logger.error("Gemini API error generating test cases for '%s': %s", ticket_id, exc)
            return Response(
                {"error": f"Gemini service error: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:
            logger.exception("Unexpected error generating test cases for '%s'.", ticket_id)
            return Response(
                {"error": "Internal server error while generating test cases."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class JiraTableCommentAPIView(APIView):
    """API #3a: Post a dictionary formatted as a table comment to a Jira ticket."""

    def post(self, request: Request) -> Response:
        serializer = JiraTableCommentRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket_id = serializer.validated_data["ticket_id"]
        comment_data = serializer.validated_data["comment_data"]
        logger.info("API request received to post table comment to Jira ticket '%s'.", ticket_id)

        try:
            comment_id = post_comment_as_table(ticket_id, comment_data)
            return Response(
                {
                    "status": "comment_posted",
                    "ticket_id": ticket_id,
                    "comment_id": comment_id,
                },
                status=status.HTTP_201_CREATED,
            )
        except JiraIntegrationError as exc:
            return _map_jira_exception(exc, ticket_id, "table comment")
        except Exception:
            logger.exception("Unexpected error posting table comment to '%s'.", ticket_id)
            return Response(
                {"error": "Internal server error while posting Jira comment."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


import re
from pathlib import Path
from uuid import uuid4

from .serializers import JiraAttachmentRequestSerializer

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TMP_REPORTS_DIR = PROJECT_ROOT / "tmp_reports"


def _build_report_filename(ticket_id: str, custom_name: str = "") -> str:
    base = custom_name.strip() or f"{ticket_id.strip().upper()}_test_plan"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_") or "dart_test_plan"
    if not safe.endswith(".md"):
        safe = f"{safe}.md"
    return safe


class JiraAttachmentAPIView(APIView):
    """Saves markdown to tmp_reports/, attaches to Jira, and deletes only on success."""

    def post(self, request: Request) -> Response:
        serializer = JiraAttachmentRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket_id = serializer.validated_data["ticket_id"].strip().upper()
        file_path = serializer.validated_data["file_path"].strip()
        markdown_text = serializer.validated_data["markdown"]
        custom_filename = serializer.validated_data["filename"]

        # Mode A: Existing file path provided directly
        if file_path:
            logger.info("API request received to attach existing file '%s' to '%s'.", file_path, ticket_id)
            try:
                filename = add_as_attachment(ticket_id, file_path)
                return Response(
                    {"status": "attached", "ticket_id": ticket_id, "filename": filename},
                    status=status.HTTP_201_CREATED,
                )
            except FileNotFoundError as exc:
                logger.warning("Attachment file not found for '%s': %s", ticket_id, exc)
                return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except JiraIntegrationError as exc:
                return _map_jira_exception(exc, ticket_id, "file attachment")
            except Exception:
                logger.exception("Unexpected error attaching file '%s' to '%s'.", file_path, ticket_id)
                return Response(
                    {"error": "Internal server error while attaching file to Jira."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

        # Mode B: Markdown provided -> save in tmp_reports/, attach, delete ONLY if successful
        if isinstance(markdown_text, str) and markdown_text.strip():
            TMP_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            report_name = _build_report_filename(ticket_id, custom_filename)
            report_path = TMP_REPORTS_DIR / f"{uuid4().hex[:8]}_{report_name}"

            report_path.write_text(markdown_text, encoding="utf-8")
            logger.info("Saved report to '%s' before attaching to '%s'.", report_path, ticket_id)

            try:
                uploaded_name = add_as_attachment(ticket_id, report_path)
            except JiraIntegrationError as exc:
                logger.warning(
                    "Jira attach failed for '%s'; keeping '%s' in tmp_reports for retry.",
                    ticket_id,
                    report_path,
                )
                return _map_jira_exception(exc, ticket_id, "file attachment")
            except Exception:
                logger.exception(
                    "Unexpected attach error for '%s'; keeping '%s' in tmp_reports for retry.",
                    ticket_id,
                    report_path,
                )
                return Response(
                    {"error": "Internal server error while attaching report to Jira."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            # Delete only after Jira attachment succeeds
            try:
                report_path.unlink(missing_ok=True)
                logger.info("Deleted temporary report '%s' after successful Jira upload.", report_path)
            except OSError as exc:
                logger.warning("Could not delete temporary report '%s': %s", report_path, exc)

            return Response(
                {"status": "attached", "ticket_id": ticket_id, "filename": uploaded_name},
                status=status.HTTP_201_CREATED,
            )

        return Response(
            {"error": "Provide either 'file_path' or non-empty 'markdown'."},
            status=status.HTTP_400_BAD_REQUEST,
        )