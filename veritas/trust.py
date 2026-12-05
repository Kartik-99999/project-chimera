"""Verifier plugin trust rules.

Two tiers, no middle ground:

PRIVILEGED — Python code reviewed by a human and committed under
:mod:`veritas.plugins`. Registration checks the function's defining
module; anything defined anywhere else is untrusted no matter what
flags it passes. Model-generated code is NEVER trusted by content:
it becomes trusted only by being saved under ``veritas/plugins/``
through normal code review.

UNTRUSTED — everything else (model output, third-party snippets,
remote fetches). Untrusted plugins must ship a capability manifest
(validated structurally by :func:`validate_manifest`), a pinned
version, and run in isolation. No isolation runtime ships with this
SDK, so executing untrusted plugin code is REFUSED
(:class:`PluginIsolationError`) — loudly, with remediation. Data-only
contracts (see :mod:`veritas.contracts`) need no trust at all.

The rule is deliberately boring: trust comes from review + tree
location, and anything else fails closed.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping

#: Modules whose callables may register as privileged predicates.
PRIVILEGED_MODULES = ("veritas.plugins",)


class UntrustedPluginError(ValueError):
    """A plugin failed the trust rules."""


class PluginIsolationError(RuntimeError):
    """Untrusted plugin code cannot execute: no isolation runtime."""


def is_privileged_callable(fn: Any) -> bool:
    """True when ``fn`` is code from a reviewed plugin module."""
    module = getattr(fn, "__module__", "")
    return (callable(fn) and isinstance(module, str)
            and module.split(".")[0:2] == ["veritas", "plugins"])


def require_privileged(fn: Any, name: str) -> None:
    """Raise UntrustedPluginError unless ``fn`` is privileged code."""
    if is_privileged_callable(fn):
        return
    module = getattr(fn, "__module__", type(fn).__name__)
    raise UntrustedPluginError(
        f"plugin {name!r} from {module!r} is untrusted: privileged "
        "predicates must be reviewed code under veritas/plugins/. "
        "Save it there through code review, or ship a declarative "
        "contract (data needs no trust). Model-generated code is "
        "never trusted by content.")


def validate_manifest(manifest: Any) -> Dict[str, Any]:
    """Validate an untrusted plugin's capability manifest.

    Required: name, version pin (exact string), capabilities
    (non-empty string list), sandbox description. Returns the
    normalized manifest. Structural only — execution is still
    refused (see :func:`refuse_untrusted_execution`).
    """
    if not isinstance(manifest, Mapping):
        raise UntrustedPluginError("manifest must be an object")
    unknown = set(manifest) - {"name", "version", "pin",
                               "capabilities", "sandbox"}
    if unknown:
        raise UntrustedPluginError(
            f"manifest has unknown keys {sorted(unknown)}")
    name = manifest.get("name")
    if not isinstance(name, str) or not name:
        raise UntrustedPluginError("manifest needs a name")
    pin = manifest.get("pin")
    if not isinstance(pin, str) or not pin:
        raise UntrustedPluginError(
            f"plugin {name!r} must pin an exact version")
    capabilities = manifest.get("capabilities")
    if (not isinstance(capabilities, list) or not capabilities
            or not all(isinstance(c, str) and c
                       for c in capabilities)):
        raise UntrustedPluginError(
            f"plugin {name!r} must declare capabilities")
    sandbox = manifest.get("sandbox")
    if not isinstance(sandbox, str) or not sandbox:
        raise UntrustedPluginError(
            f"plugin {name!r} must name its sandbox")
    return {"name": name, "version": manifest.get("version", pin),
            "pin": pin, "capabilities": list(capabilities),
            "sandbox": sandbox}


def refuse_untrusted_execution(name: str) -> None:
    """Always raises: no isolation runtime ships with this SDK."""
    raise PluginIsolationError(
        f"plugin {name!r} is untrusted and no isolation runtime is "
        "available: refusing to execute. Review it into "
        "veritas/plugins/ or express it as declarative predicates.")


_PRIVILEGED_PREDICATES: Dict[str, Callable[..., Any]] = {}


def register_python_predicate(name: str, fn: Callable[..., Any]) -> str:
    """Register a privileged Python predicate extension.

    ``fn`` must be reviewed code under ``veritas/plugins/``
    (checked by module); anything else raises UntrustedPluginError.
    Re-registering an identical binding is a no-op; rebinding
    raises.
    """
    if not isinstance(name, str) or not name:
        raise UntrustedPluginError("predicate needs a name")
    require_privileged(fn, name)
    prior = _PRIVILEGED_PREDICATES.get(name)
    if prior is not None and prior is not fn:
        raise UntrustedPluginError(
            f"predicate {name!r} is already registered")
    _PRIVILEGED_PREDICATES[name] = fn
    return name


def get_python_predicate(name: Any) -> Any:
    """The registered privileged predicate, or None."""
    return _PRIVILEGED_PREDICATES.get(name) \
        if isinstance(name, str) else None
