"""Publish complete outputs while keeping existing results intact."""

import hashlib
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_output(target: Path):
    with staged_outputs((target,)) as (staged,):
        yield staged


@contextmanager
def staged_outputs(targets: tuple[Path, ...]):
    parent = targets[0].parent
    for target in targets:
        if os.path.lexists(target):
            raise FileExistsError(f"Output already exists: {target}")
    parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".dxdata-", dir=parent) as temp_dir:
        paths = tuple(Path(temp_dir) / str(index) for index in range(len(targets)))
        yield paths

        # Serialize the existence checks and publication across converter processes.
        with ExitStack() as locks:
            for target in targets:
                key = hashlib.sha256(target.name.casefold().encode("utf-8")).hexdigest()
                lock = parent / f".dxdata-lock-{key}"
                try:
                    lock.mkdir()
                except FileExistsError:
                    raise FileExistsError(f"Output is being published: {target}") from None
                locks.callback(lock.rmdir)
            for target in targets:
                if os.path.lexists(target):
                    raise FileExistsError(f"Output already exists: {target}")

            published = []
            try:
                for staged, target in zip(paths, targets, strict=True):
                    staged.rename(target)
                    published.append((staged, target))
            except BaseException:
                for staged, target in reversed(published):
                    target.rename(staged)
                raise
