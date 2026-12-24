from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AuditLog
from .redact import redact


def audit(db: Session, actor: str, action: str, entity_type: str, entity_id: str | int, **detail) -> None:
    db.add(AuditLog(actor=actor, action=action, entity_type=entity_type, entity_id=str(entity_id), detail=redact(detail)))
