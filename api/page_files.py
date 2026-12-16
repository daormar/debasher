from starlette.responses import Response
from starlette.staticfiles import StaticFiles


class PageFiles(StaticFiles):
    """
    The files of the built frontend, served so that the browser asks the
    backend again each time it opens the page: it keeps its copy, and checks
    with the ETag that it is still the one installed. Without this, a browser
    may take the page from its cache without asking, for longer the older the
    page is, and show the web UI of a version that has been replaced since;
    the token after "#" in the address is not part of the request and does
    not make it ask. No other page may show the editor in a frame.
    """

    def file_response(self, *args, **kwargs) -> Response:
        """Takes the arguments of StaticFiles.file_response; returns its
        response with the headers "Cache-Control: no-cache" and
        "X-Frame-Options: DENY"."""
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        # A page that laid the editor, invisible, over a button of its own
        # would have the user press the editor without knowing (clickjacking)
        response.headers["X-Frame-Options"] = "DENY"
        return response
