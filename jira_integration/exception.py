class JiraIntegrationError(Exception):
    """Base exception for errors raised by the Jira integration layer."""


class InvalidJiraTicketError(JiraIntegrationError):
    """Raised when the provided Jira ticket ID format or value is invalid."""


class JiraTicketNotFoundError(JiraIntegrationError):
    """Raised when the requested Jira issue does not exist or is inaccessible."""


class JiraAuthenticationError(JiraIntegrationError):
    """Raised when Jira credentials or permissions fail."""


class JiraAPIError(JiraIntegrationError):
    """Raised when Jira returns an unexpected error or is unreachable."""