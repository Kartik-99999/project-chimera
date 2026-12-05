"""Operator tools: typed, Guard-mediated execution adapters (G15).

Every tool declares its name, effects, parameter schema, and
timeout; :func:`invoke` validates params, authorizes the exact call
through Guard, executes, and returns the result SEPARATE from an
independently captured observation. Nothing here runs model-
generated shell strings, touches host credentials, or writes
outside explicit disposable roots.
"""

from __future__ import annotations

TOOLS_VERSION = 1
