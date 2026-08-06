"""The endpoints, one module per resource.

Every router is registered explicitly in :func:`api.main.create_app` rather than
discovered, for the same reason ``cli/app.py`` lists its commands: a mistyped
module name should fail at startup, not produce an API quietly missing a
resource.
"""

from api.routers import health, jobs, papers, query, review

__all__ = ["health", "jobs", "papers", "query", "review"]
