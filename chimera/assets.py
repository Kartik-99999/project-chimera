"""Shipped-asset resolution (standard library only).

``demo_asset_path`` used to live in ``chimera.agent``; it moved here
so harness-side code (``benchmarks.baseline_a``) can resolve the same
installed copy without importing the agent. ``chimera.agent`` keeps a
delegating alias, and the parity test still pins both URL builders.
"""

from __future__ import annotations

from pathlib import Path

_DEMO_ASSET_NAMES = ("index.html", "contact.html")


def _repo_root() -> Path:
    """Repository root when running from source (indirect for tests)."""
    return Path(__file__).resolve().parent.parent


def demo_asset_path(name: str) -> Path:
    """Resolve a ``demo_app`` page to a loadable file.

    Prefers the source-tree copy (stable ``file://`` URLs for every
    existing trace and test); falls back to the copy shipped inside
    the installed ``chimera`` package (unpacked to a content-hashed
    cache dir) when running without the source tree. The two copies
    are pinned byte-identical by ``test_demo_assets_match_repo``.
    """
    if name not in _DEMO_ASSET_NAMES:
        raise ValueError(f"unknown demo asset {name!r}")
    repo = _repo_root() / "demo_app" / name
    if repo.is_file():
        return repo
    import hashlib
    import os
    import tempfile

    from importlib import resources as _resources

    data = (_resources.files("chimera") / "data" / "demo" / name
            ).read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:16]
    uid = os.getuid() if hasattr(os, "getuid") else 0
    # Per-UID, owner-only cache dir: /tmp is world-writable and the
    # digest is public, so a shared predictable path would let any
    # local user plant the HTML another user then loads. If the cache
    # dir is missing, foreign-owned, or uncooperative, fall back to a
    # fresh private directory instead of trusting it.
    cache_dir = None
    try:
        uid_dir = Path(tempfile.gettempdir()) / f"chimera-demo-{uid}"
        uid_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(uid_dir, 0o700)
        if uid_dir.stat().st_uid == uid:
            cache_dir = uid_dir / digest
            cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:  # noqa: BLE001 — fall through to private dir
        cache_dir = None
    if cache_dir is None:
        cache_dir = Path(tempfile.mkdtemp(prefix="chimera-demo-"))
    cached = cache_dir / name
    if cached.is_file():
        if hashlib.sha256(cached.read_bytes()).hexdigest()[:16] \
                != digest:
            raise ValueError(f"demo asset cache poisoned: {cached}")
        return cached
    cached.write_bytes(data)
    return cached
