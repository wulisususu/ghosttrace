# SPDX-License-Identifier: Apache-2.0
# Provenance: original (shim)
# Bridges vendored LayerTrace modules to GhostTrace settings.
"""LayerTrace ``apps.control_plane.config`` shim.

GhostTrace ``Settings`` carries every LayerTrace field name with the same default.
"""

from ghosttrace.config import Settings, get_settings

__all__ = ["Settings", "get_settings"]
