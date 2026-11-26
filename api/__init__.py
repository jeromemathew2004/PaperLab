"""The HTTP surface: FastAPI over the engine, and nothing more.

Organised the conventional FastAPI way -- ``routers/`` for endpoints,
``schemas/`` for the Pydantic request and response models, ``middleware/`` for
auth and rate limiting, ``exceptions/`` for the error envelope,
``services/`` for the HTTP-shaped work a router should not do inline,
``dependencies.py`` for injection and ``config.py`` for settings.

**Every router delegates to :mod:`core.services`.** This package owns HTTP
concerns: parsing and validating requests, serialising responses, status codes,
authentication, streaming, and turning a domain exception into an error
envelope. It owns no pipeline, no retrieval, no persistence logic. The CLI calls
the same composition root, which is what makes "a fix to retrieval reaches every
surface at once" true rather than aspirational -- and it is why ``api/services/``
holds things like *where an upload is written to disk*, never *what happens to
it afterwards*.

The canonical endpoint contract is ``system_design_document.md`` §7. Once this
package is running, its generated OpenAPI document at ``/docs`` is the ground
truth and §7 is kept in step with it, rather than the other way round.
"""
