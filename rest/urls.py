from django.urls import path

from .views import (
    GenerateTestCasesAPIView,
    JiraAttachmentAPIView,
    JiraTableCommentAPIView,
    JiraTicketDetailAPIView,
)

urlpatterns = [
    path("jira/ticket/", JiraTicketDetailAPIView.as_view(), name="jira-ticket-detail"),
    path("agent/generate/", GenerateTestCasesAPIView.as_view(), name="agent-generate-tests"),
    path("jira/comment/", JiraTableCommentAPIView.as_view(), name="jira-table-comment"),
    path("jira/attach/", JiraAttachmentAPIView.as_view(), name="jira-attachment"),
]