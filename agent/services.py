import importlib
import logging
import sys
import time
from pathlib import Path
from typing import Any

# ==============================================================================
# Direct-Execution Path & Package Setup
# Allows running `python agent/services.py` directly as well as via `python -m`
# or Django imports.
# ==============================================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if __package__ in (None, ""):
    __package__ = "agent"
    sys.modules.setdefault(__package__, importlib.import_module(__package__))

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from config_parser import Gemini as GeminiConfig

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
PROMPT_DIR = APP_DIR / "prompts"
SYSTEM_PROMPT_PATH = PROMPT_DIR / "system_prompt.md"
USER_PROMPT_PATH = PROMPT_DIR / "user_prompt.md"


def _configure_standalone_logging(level: int = logging.INFO) -> None:
    """Attach a console handler when executing this module directly."""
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


class DartReadmeService:
    """Generates a reviewed README-style test-case document from Jira ticket details."""

    _TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

    def __init__(self, gemini_config: GeminiConfig | None = None) -> None:
        self._gemini_config = gemini_config or GeminiConfig()

    @staticmethod
    def _load_prompt(path: Path) -> str:
        """Read and return a prompt template file from disk."""
        if not path.exists() or not path.is_file():
            logger.error("Prompt file missing at path: %s", path)
            raise FileNotFoundError(f"Prompt file not found: {path}")
        return path.read_text(encoding="utf-8").strip()

    def _build_user_prompt(self, jira_detail: dict[str, Any], extra_instructions: str = "") -> str:
        """Validate Jira ticket fields and populate user_prompt.md."""
        if not isinstance(jira_detail, dict):
            raise ValueError("jira_detail must be a dictionary.")

        ticket_id = str(jira_detail.get("id") or jira_detail.get("ticket_id") or "").strip()
        title = str(jira_detail.get("title") or "").strip()
        description = str(jira_detail.get("description") or "").strip()

        if not ticket_id and not title and not description:
            raise ValueError(
                "jira_detail must contain at least one of 'id', 'title', or 'description'."
            )

        template = self._load_prompt(USER_PROMPT_PATH)
        prompt = (
            template.replace("{ticket_id}", ticket_id or "N/A")
            .replace("{title}", title or "Untitled Ticket")
            .replace("{description}", description or "No description provided.")
        )

        custom_focus = str(extra_instructions or "").strip()
        if custom_focus:
            prompt = f"{prompt}\n\n### Additional User Focus\n{custom_focus}"

        return prompt

    def _call_model_with_retry(
        self,
        client: genai.Client,
        model_name: str,
        user_prompt: str,
        system_prompt: str,
        max_retries: int = 2,
        base_delay_sec: float = 1.5,
    ) -> str:
        """Call a specific Gemini model with exponential backoff on transient HTTP errors."""
        for attempt in range(max_retries + 1):
            try:
                logger.info(
                    "Calling Gemini model '%s' (attempt %d/%d).",
                    model_name,
                    attempt + 1,
                    max_retries + 1,
                )
                response = client.models.generate_content(
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                    ),
                )
                return (response.text or "").strip()
            except genai_errors.APIError as exc:
                status = getattr(exc, "code", None)
                if status in self._TRANSIENT_STATUS_CODES and attempt < max_retries:
                    sleep_for = base_delay_sec * (2**attempt)
                    logger.warning(
                        "Transient Gemini error (HTTP %s) on '%s'. Retrying in %.1fs...",
                        status,
                        model_name,
                        sleep_for,
                    )
                    time.sleep(sleep_for)
                    continue
                logger.error(
                    "Gemini APIError on model '%s' (HTTP %s): %s",
                    model_name,
                    status,
                    exc,
                )
                raise

        raise RuntimeError(f"Exhausted retries for Gemini model '{model_name}'.")

    def generate_readme(
        self,
        jira_detail: dict[str, Any],
        extra_instructions: str = "",
    ) -> str:
        """Accept a Jira detail dict and return the README Markdown response from Gemini."""
        system_prompt = self._load_prompt(SYSTEM_PROMPT_PATH)
        user_prompt = self._build_user_prompt(
            jira_detail,
            extra_instructions=extra_instructions,
        )

        api_key = self._gemini_config.get_key().strip()
        primary_model = (
            self._gemini_config.get_reviewer_model().strip()
            or self._gemini_config.get_designer_model().strip()
        )
        fallback_model = self._gemini_config.get_designer_model().strip()

        if not api_key:
            raise ValueError("Gemini api_key is empty in config.ini.")
        if not primary_model:
            raise ValueError("No Gemini model configured in config.ini.")

        # Try primary model first, then fall back to secondary model if distinct
        models_to_try = [primary_model]
        if fallback_model and fallback_model != primary_model:
            models_to_try.append(fallback_model)

        ticket_label = str(jira_detail.get("id") or "N/A")
        logger.info("Starting DART README generation for ticket '%s'.", ticket_label)

        with genai.Client(api_key=api_key) as client:
            for idx, model_name in enumerate(models_to_try):
                try:
                    markdown_output = self._call_model_with_retry(
                        client=client,
                        model_name=model_name,
                        user_prompt=user_prompt,
                        system_prompt=system_prompt,
                    )
                    logger.info(
                        "Received README response from '%s' (%d chars).",
                        model_name,
                        len(markdown_output),
                    )
                    return markdown_output
                except genai_errors.APIError as exc:
                    is_last_model = idx == len(models_to_try) - 1
                    status = getattr(exc, "code", None)
                    if not is_last_model and status in self._TRANSIENT_STATUS_CODES:
                        next_model = models_to_try[idx + 1]
                        logger.warning(
                            "Model '%s' unavailable (HTTP %s). Falling back to '%s'.",
                            model_name,
                            status,
                            next_model,
                        )
                        continue
                    raise

        raise RuntimeError(f"Unable to generate README for ticket '{ticket_label}'.")


_default_service = DartReadmeService()


def generate_dart_readme(
    jira_detail: dict[str, Any],
    extra_instructions: str = "",
) -> str:
    """Module-level helper accepting a Jira dict and returning README Markdown."""
    return _default_service.generate_readme(
        jira_detail,
        extra_instructions=extra_instructions,
    )


if __name__ == "__main__":
    _configure_standalone_logging(logging.INFO)
    sample_jira_input = {
        "id": "SE-12",
        "title": "User Login with OTP",
        "description": "Allow users to sign in with registered email and a 6-digit one-time password.",
    }
    print(generate_dart_readme(sample_jira_input))