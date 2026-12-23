"""title and last activity of a conversation, for the list of trips"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("title", sa.String(length=120), nullable=True))
    op.add_column(
        "conversations",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    # Old conversations keep their order instead of all being from the day of this change.
    op.execute("update conversations set updated_at = created_at")


def downgrade() -> None:
    op.drop_column("conversations", "updated_at")
    op.drop_column("conversations", "title")
