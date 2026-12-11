from jira import JIRA
from config_parser import Jira


def connect_jira() -> JIRA:
    """Establishes an authenticated JIRA client using [jira] from config.ini."""
    cfg = Jira()
    return JIRA(
        server=cfg.get_url(),
        basic_auth=(cfg.get_email(), cfg.get_key()),
    )


def verify_connection() -> dict:
    """Verifies credentials and server reachability against Jira."""
    client = connect_jira()
    user = client.myself()
    projects = client.projects()
    return {
        "connected": True,
        "account": user.get("displayName") or user.get("emailAddress"),
        "visible_projects": [p.key for p in projects],
    }


if __name__ == "__main__":
    info = verify_connection()
    print("Connected:", info["connected"])
    print("Account:", info["account"])
    print("Visible projects:", info["visible_projects"])