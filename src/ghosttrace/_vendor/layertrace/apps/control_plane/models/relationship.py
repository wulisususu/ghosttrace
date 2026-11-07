# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-vendored
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/models/relationship.py
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: see src/ghosttrace/_vendor/layertrace/UPSTREAM.md
"""时态关系模型（data-model.md 2.3）。

首版允许的 8 类有向关系（from_kind type to_kind）：
  host hosts vm / vm contains container / container runs service_instance /
  service_instance instance_of service / service depends_on service /
  vm attached_to vgpu / vgpu backed_by gpu / resource belongs_to project

类型白名单在 CHECK 中固化；端点 kind 与类型的组合校验由库存服务
（apps/control_plane/inventory）在写入前执行。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    UUID,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

# GhostTrace: the ORM class lives in ghosttrace.db.models (portable types); only the
# relationship vocabulary below is used from this module.

RELATIONSHIP_TYPES = (
    "hosts",
    "contains",
    "runs",
    "instance_of",
    "depends_on",
    "attached_to",
    "backed_by",
    "belongs_to",
)

# 端点 kind 与关系类型的合法组合（服务层校验用）
ALLOWED_RELATION_PAIRS = {
    ("host", "hosts", "vm"),
    ("vm", "contains", "container"),
    ("container", "runs", "service_instance"),
    ("service_instance", "instance_of", "service"),
    ("service", "depends_on", "service"),
    ("service_instance", "depends_on", "service_instance"),
    ("vm", "attached_to", "vgpu"),
    ("vgpu", "backed_by", "gpu"),
    ("project", "belongs_to", "project"),
    ("host", "belongs_to", "project"),
    ("vm", "belongs_to", "project"),
    ("container", "belongs_to", "project"),
    ("service", "belongs_to", "project"),
    ("service_instance", "belongs_to", "project"),
    ("gpu", "belongs_to", "project"),
    ("vgpu", "belongs_to", "project"),
}


# GhostTrace adaptation: the LayerTrace ORM class was removed here to avoid a second
# mapping of the same table; the adapted model is re-exported instead.
from ghosttrace.db.models import Relationship  # noqa: E402,F401
