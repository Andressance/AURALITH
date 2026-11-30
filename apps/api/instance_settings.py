"""Read and write small instance-wide preferences."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from apps.api.models import InstanceSetting

# How new uploads are stored: "mirror" (a copy on every backend) or "balance"
# (each song on a single backend). Chosen by the owner in the profile page.
STORAGE_MODE_KEY = "storage_mode"


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(InstanceSetting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(InstanceSetting, key)
    if row is None:
        db.add(InstanceSetting(key=key, value=str(value)))
        return
    row.value = str(value)
    row.updated_at = datetime.now(timezone.utc)
