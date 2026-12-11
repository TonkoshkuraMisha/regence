"""
No route accepts a file from a player yet (task 49.4): images bring the duty to keep illegal content - above all the
sexual abuse of children - off the site, and a child's photo carries its location in its EXIF data. docs/UPLOADS.md lists
what must exist before the first upload route (task 41.3: storage with backups, EXIF removal, a content check, moderation
before showing, no images on kid-mode accounts, a removal and reporting path). This guard fails on any route with a file
or form-file parameter, so the first one cannot ship without that list being met and this guard consciously changed.
"""

from fastapi import UploadFile
from fastapi.routing import APIRoute

from src.main import app


def _params(dependant):
    yield from dependant.body_params
    for sub in dependant.dependencies:
        yield from _params(sub)


def _routes(routes, prefix=""):
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif hasattr(route, "original_router"):
            yield from _routes(route.original_router.routes, prefix + route.include_context.prefix)


def test_no_route_takes_a_file():
    taking = []
    for path, route in _routes(app.routes):
        for param in _params(route.dependant):
            annotation = getattr(param.field_info, "annotation", None) or getattr(param, "type_", None)
            if annotation in (UploadFile, bytes) or "UploadFile" in repr(annotation):
                taking.append(path)
    assert not taking, f"routes that take a file (see docs/UPLOADS.md before shipping one): {taking}"
