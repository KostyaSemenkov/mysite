"""Add board kind and Excalidraw sketch scenes."""

import sqlalchemy as sa
from alembic import op

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('boards', sa.Column(
        'kind', sa.String(10), nullable=False, server_default='flow',
    ))
    op.create_table(
        'board_scenes',
        sa.Column('board_id', sa.String(36),
                  sa.ForeignKey('boards.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('scene', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('updated_by', sa.String(36),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('board_scenes')
    with op.batch_alter_table('boards') as batch:
        batch.drop_column('kind')
