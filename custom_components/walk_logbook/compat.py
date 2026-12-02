"""Schema-library shim.

Home Assistant 2026.11 replaced ``voluptuous`` with ``probatio`` (same API).
Import whichever one this Home Assistant ships so the integration runs on both.
"""

from __future__ import annotations

try:
    import probatio as vol
except ImportError:  # Home Assistant < 2026.11
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
