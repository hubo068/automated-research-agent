"""Windows emulation for POSIX workflow tests, never installed on the server."""
from pathlib import Path
import time


def replace_with_retry(source, target, replace=Path.replace):
    # Windows may briefly hold a handle to a newly created file. POSIX permits
    # renaming it or its parent even while a reader has such a handle open.
    for attempt in range(8):
        try:
            return replace(source, target)
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32) or attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))
