from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie


@ensure_csrf_cookie
def index(request):
    """Render the DART UI with CSRF cookie available for API POST calls."""
    return render(request, "frontend/index.html")