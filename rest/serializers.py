from rest_framework import serializers


class JiraTicketRequestSerializer(serializers.Serializer):
    ticket_id = serializers.CharField(max_length=50)


class GenerateTestCasesRequestSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=50)
    title = serializers.CharField(allow_blank=True, required=False, default="")
    description = serializers.CharField(allow_blank=True, required=False, default="")
    extra_instructions = serializers.CharField(allow_blank=True, required=False, default="")


class JiraTableCommentRequestSerializer(serializers.Serializer):
    ticket_id = serializers.CharField(max_length=50)
    comment_data = serializers.DictField()


class JiraAttachmentRequestSerializer(serializers.Serializer):
    ticket_id = serializers.CharField(max_length=50)
    file_path = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    markdown = serializers.CharField(required=False, allow_blank=True, default="")
    filename = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")