"""add group_orders and group_order_items tables

Revision ID: 9f1c2e7a4b10
Revises: 3d8ccb90fbb2
Create Date: 2026-12-26 10:25:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "9f1c2e7a4b10"
down_revision: Union[str, None] = "3d8ccb90fbb2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("share_code", sa.String(length=16), nullable=False),
        sa.Column("host_user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'LOADED_TO_CART', 'CLOSED')",
            name=op.f("ck_group_orders_valid_group_status"),
        ),
        sa.ForeignKeyConstraint(["host_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_group_orders_host_user_id"), "group_orders", ["host_user_id"], unique=False)
    op.create_index(op.f("ix_group_orders_restaurant_id"), "group_orders", ["restaurant_id"], unique=False)
    op.create_index(op.f("ix_group_orders_share_code"), "group_orders", ["share_code"], unique=True)
    op.create_index("ix_group_orders_host_created", "group_orders", ["host_user_id", "created_at"], unique=False)

    op.create_table(
        "group_order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_order_id", sa.Uuid(), nullable=False),
        sa.Column("added_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("added_by_name", sa.String(length=80), nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_snapshot", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 20", name=op.f("ck_group_order_items_valid_group_item_qty")),
        sa.CheckConstraint("unit_price_snapshot > 0", name=op.f("ck_group_order_items_positive_group_item_price")),
        sa.ForeignKeyConstraint(["added_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_order_id"], ["group_orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_group_order_items_added_by_user_id"), "group_order_items", ["added_by_user_id"], unique=False
    )
    op.create_index(op.f("ix_group_order_items_dish_id"), "group_order_items", ["dish_id"], unique=False)
    op.create_index(
        op.f("ix_group_order_items_group_order_id"), "group_order_items", ["group_order_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_group_order_items_group_order_id"), table_name="group_order_items")
    op.drop_index(op.f("ix_group_order_items_dish_id"), table_name="group_order_items")
    op.drop_index(op.f("ix_group_order_items_added_by_user_id"), table_name="group_order_items")
    op.drop_table("group_order_items")
    op.drop_index("ix_group_orders_host_created", table_name="group_orders")
    op.drop_index(op.f("ix_group_orders_share_code"), table_name="group_orders")
    op.drop_index(op.f("ix_group_orders_restaurant_id"), table_name="group_orders")
    op.drop_index(op.f("ix_group_orders_host_user_id"), table_name="group_orders")
    op.drop_table("group_orders")
