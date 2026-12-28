"""Worker budget for independent AV2 development jobs."""
import os

DEFAULT = 4
WORKERS = range(1, DEFAULT + 1)


def worker_count(explicit=None):
    """An explicit preview or CLI choice takes precedence over the shell."""
    if explicit is not None:
        if type(explicit) is not int or explicit not in WORKERS:
            raise ValueError("expected 1 to 4 workers")
        return explicit
    value = os.environ.get("AV2_WORKERS", str(DEFAULT))
    if value not in tuple(map(str, WORKERS)):
        raise ValueError("AV2_WORKERS must be 1, 2, 3 or 4")
    return int(value)
