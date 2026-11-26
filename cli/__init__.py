"""The ``rag`` command line — the developer interface to the platform.

A thin shell over :mod:`core.services`, deliberately. Every command resolves
settings, asks the composition root for a finished service, calls it, and
formats the result. **No business logic lives here**: the REST API calls the
same services, so there is one implementation of the platform's behaviour and a
fix reaches both surfaces at once. A command that starts to look like a pipeline
belongs in ``core/``.
"""
