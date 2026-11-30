"""user_activity_logs: result_count for searches

How many products a search found. The keyword ranking skips searches that found nothing (typos,
joke queries). It lives in its own column, not only in `detail`, because the app account is not
allowed to read `detail` (scripts/harden_db_privileges.sql grants SELECT on result_count only).
Existing search rows are backfilled from detail.total; rows without one (seeded demo data) stay NULL.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-30 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('user_activity_logs', sa.Column('result_count', sa.Integer(), nullable=True))
    op.execute(
        "UPDATE user_activity_logs "
        "SET result_count = CAST(JSON_VALUE(detail, '$.total') AS UNSIGNED) "
        "WHERE activity_type = 'search' AND JSON_VALUE(detail, '$.total') IS NOT NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('user_activity_logs', 'result_count')
