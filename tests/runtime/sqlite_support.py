from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator


@contextmanager
def open_sqlite(*args: Any, **kwargs: Any) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on failure, and always close the handle.

    ``with sqlite3.connect(...) as db`` only manages the transaction; it does
    not close the connection. On Windows an unclosed handle keeps the database
    file locked and breaks temporary-directory cleanup.
    """

    db = sqlite3.connect(*args, **kwargs)
    try:
        yield db
    except BaseException:
        db.rollback()
        raise
    else:
        db.commit()
    finally:
        db.close()
