from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from django.core.files import locks


@contextmanager
def gathering_run_lock(name: str) -> Iterator[bool]:
    """Захватить блокировку имени в общем томе воркеров до закрытия дескриптора."""
    directory = Path(settings.LOGGING_DIR) / ".gathering-locks"
    directory.mkdir(exist_ok=True)
    filename = sha256(name.encode("utf-8")).hexdigest()
    # Файл остаётся на месте: все процессы должны блокировать один и тот же inode.
    with (directory / filename).open("ab") as lock_file:
        yield locks.lock(lock_file, locks.LOCK_EX | locks.LOCK_NB)
