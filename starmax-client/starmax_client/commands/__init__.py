"""``starmax_client.commands`` — command builders, split into per-domain modules.

Layout
------
* ``base``   — the original flat builders (bind / set-time / notify / find / health-sync /
  alarm / weather), decoded from real captures. Re-exported here so legacy imports
  (``from starmax_client import commands as C``; ``C.build_bind`` …) keep working.
* ``health`` / ``settings`` / ``notify`` / ``files`` — per-domain command groups. Each exposes
  a ``COMMANDS`` dict ``{name: builder}`` and ``register(subparsers, client=None)`` for the CLI.

Discovery
---------
The CLI/integration layer (module B5) enumerates the group modules via
:func:`iter_command_modules` rather than importing each by name — drop a new
``commands/<group>.py`` that defines ``register`` and it is picked up automatically.

Clean-room: everything under this package is the STANDALONE lane (Track B) and MAY use the
APK schema. It must never inform the Gadgetbridge PR.
"""
from __future__ import annotations

# Backward-compatible re-export of the legacy flat builders (keeps cli.py + existing tests green).
from starmax_client.commands.base import *  # noqa: F401,F403
from starmax_client.commands import base  # noqa: F401  (also reachable as commands.base)


def iter_command_modules():
    """Yield each per-domain command-group module that defines ``register()``.

    Lazily imports the sibling modules (``base`` excluded) so a broken/half-written group
    module cannot break ``import starmax_client.commands`` for everyone else. Used by B5's
    CLI wiring and its dry-run smoke test.
    """
    import importlib
    import pkgutil

    for info in pkgutil.iter_modules(__path__):
        if info.name in ("base", "__init__"):
            continue
        try:
            mod = importlib.import_module(f"{__name__}.{info.name}")
        except Exception:  # noqa: BLE001 — a broken sibling shouldn't kill discovery
            continue
        if hasattr(mod, "register") and hasattr(mod, "COMMANDS"):
            yield mod
