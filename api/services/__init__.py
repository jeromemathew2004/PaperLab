"""HTTP-shaped work that a router should not do inline, and core must not do at all.

The dividing line: this package handles things that only exist *because* the
request arrived over HTTP -- writing an ``UploadFile`` to disk under a safe
name, framing an answer as server-sent events. What happens to a paper after it
is on disk, and how an answer is produced, are the engine's, and live in
``core/``.

Applying that line strictly is what keeps the CLI and the API from diverging:
anything either of them could want is in the composition root, and only the
genuinely HTTP-specific remainder is here.
"""

from api.services.papers import StoredUpload, store_upload
from api.services.query import answer_events

__all__ = ["StoredUpload", "answer_events", "store_upload"]
