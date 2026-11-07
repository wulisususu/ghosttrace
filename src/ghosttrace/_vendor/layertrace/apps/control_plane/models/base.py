# SPDX-License-Identifier: Apache-2.0
# Provenance: original (shim)
# Bridges vendored LayerTrace modules to GhostTrace declarative base.
from ghosttrace.db.base import PROVENANCE_CHECK, PROVENANCE_VALUES, Base, UUIDPrimaryKey

__all__ = ["PROVENANCE_CHECK", "PROVENANCE_VALUES", "Base", "UUIDPrimaryKey"]
