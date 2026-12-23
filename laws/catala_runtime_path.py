"""Puts the Catala Python runtime (installed with Catala via opam) on sys.path."""

import os
import sys
from pathlib import Path


def ensure_catala_runtime() -> None:
    try:
        import catala_runtime  # noqa: F401, PLC0415
        return
    except ImportError:
        pass
    candidates = []
    prefix = os.environ.get("OPAM_SWITCH_PREFIX")
    if prefix:
        candidates.append(Path(prefix) / "lib/catala/runtime/python/src/catala")
    candidates.append(Path.home() / ".opam/default/lib/catala/runtime/python/src/catala")
    for path in candidates:
        if (path / "catala_runtime.py").exists():
            sys.path.insert(0, str(path))
            return
    raise ImportError(
        "catala_runtime not found. Install Catala with opam ('opam install catala.1.3.2'). If it is "
        "installed in a switch not called 'default', run 'eval $(opam env)' or set OPAM_SWITCH_PREFIX."
    )
