"""Safe cleanup helper for stale automated evaluation users.

Dry-run by default: reports how many ``is_eval_user=True`` records are older
than ``--older-than-hours`` without modifying the database. Pass ``--apply``
to actually delete them (cascading their conversations, confirmations, and
orders). Regular user accounts are never touched.

Usage:
    Set-Location backend
    .\\.venv\\Scripts\\python.exe scripts/cleanup_eval_users.py
    .\\.venv\\Scripts\\python.exe scripts/cleanup_eval_users.py --older-than-hours 24 --apply
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.database import create_db_engine  # noqa: E402
from app.models import Conversation, Order, OrderConfirmation, User  # noqa: E402


def cleanup_stale_eval_users(
    db: Session,
    *,
    older_than_hours: float = 24.0,
    apply: bool = False,
) -> int:
    """Find (and optionally delete) eval users created before the cutoff."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)
    ids = list(
        db.execute(
            select(User.id).where(
                User.is_eval_user.is_(True),
                User.created_at < cutoff,
            )
        )
        .scalars()
        .all()
    )
    if apply and ids:
        db.execute(delete(Conversation).where(Conversation.user_id.in_(ids)))
        db.execute(delete(Order).where(Order.user_id.in_(ids)))
        db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(ids)))
        db.execute(delete(User).where(User.id.in_(ids)))
        db.commit()
    return len(ids)


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean up stale eval users (dry-run by default).")
    parser.add_argument("--older-than-hours", type=float, default=24.0)
    parser.add_argument("--apply", action="store_true", help="Actually delete matching eval users.")
    args = parser.parse_args()

    engine = create_db_engine(get_settings().database_url)
    try:
        with Session(engine) as db:
            count = cleanup_stale_eval_users(
                db,
                older_than_hours=args.older_than_hours,
                apply=args.apply,
            )
            mode = "DELETED" if args.apply else "DRY-RUN (would delete)"
            print(f"{mode}: {count} eval user(s) older than {args.older_than_hours}h.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
