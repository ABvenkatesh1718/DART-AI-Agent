import logging
from google import genai
from google.genai import types

from config_parser import Gemini

# System and user prompt constants
SYSTEM_PROMPT = "You are a helpful AI assistant."
USER_PROMPT = "Hi this is my first post api from python to gemini"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
)
logger = logging.getLogger(__name__)


def main() -> None:
    cfg = Gemini()
    api_key = cfg.get_key()
    model_name = cfg.get_designer_model()

    logger.info("Sending welcome prompt to Gemini model '%s'...", model_name)

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name,
        contents=USER_PROMPT,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
        ),
    )

    logger.info("Response received from Gemini.")
    print(response.text)


if __name__ == "__main__":
    main()