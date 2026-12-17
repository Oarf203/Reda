"""Redirect policy for requests carrying credentials or scoped payloads."""
from urllib import request


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None
