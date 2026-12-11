import configparser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_INI_PATH = BASE_DIR / "config.ini"


class _BaseIniSection:
    """Loads config.ini from the same directory as this file."""

    def __init__(self, section: str, ini_path: Path = DEFAULT_INI_PATH) -> None:
        self.section = section
        self.ini_path = Path(ini_path)
        self._parser = configparser.ConfigParser()
        if not self.ini_path.exists():
            raise FileNotFoundError(f"INI file not found: {self.ini_path}")
        self._parser.read(self.ini_path, encoding="utf-8")

    def _get_value(self, option: str) -> str:
        if not self._parser.has_section(self.section):
            raise KeyError(f"Section '[{self.section}]' not found in {self.ini_path}")
        if not self._parser.has_option(self.section, option):
            raise KeyError(f"Key '{option}' not found in '[{self.section}]'")
        return self._parser.get(self.section, option).strip()


class Gemini(_BaseIniSection):
    """Reads [gemini] values from config.ini in the same folder."""

    def __init__(self) -> None:
        super().__init__(section="gemini")

    def get_key(self) -> str:
        return self._get_value("api_key")

    def get_designer_model(self) -> str:
        return self._get_value("designer_model")

    def get_reviewer_model(self) -> str:
        return self._get_value("reviewer_model")

    def get_model_name(self) -> str:
        return self.get_designer_model()


class Jira(_BaseIniSection):
    """Reads [jira] values from config.ini in the same folder."""

    def __init__(self) -> None:
        super().__init__(section="jira")

    def get_key(self) -> str:
        return self._get_value("api_token")

    def get_url(self) -> str:
        return self._get_value("url").rstrip("/")

    def get_email(self) -> str:
        return self._get_value("email")
        
if __name__ == "__main__":
    gemini = Gemini()
    print(f"Gemini API Key: {gemini.get_key()}")
    print(f"Gemini Designer Model: {gemini.get_designer_model()}")
    print(f"Gemini Reviewer Model: {gemini.get_reviewer_model()}")
    jira = Jira()
    print(f"Jira API Token: {jira.get_key()}")
    print(f"Jira URL: {jira.get_url()}")
    print(f"Jira Email: {jira.get_email()}")