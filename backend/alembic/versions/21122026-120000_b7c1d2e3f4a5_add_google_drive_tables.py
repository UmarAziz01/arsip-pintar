"""add google drive tables

Revision ID: b7c1d2e3f4a5
Revises: 3a1b2c3d4e5f
Create Date: 2026-12-21 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b7c1d2e3f4a5'
down_revision: Union[str, None] = '3a1b2c3d4e5f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'google_drive_tokens',
        sa.Column('id_user', sa.UUID(), nullable=False),
        sa.Column('refresh_token', sa.Text(), nullable=False),
        sa.Column('access_token', sa.Text(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('scope', sa.Text(), nullable=True),
        sa.Column('google_email', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['id_user'], ['users_arsip.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id_user'),
    )

    op.create_table(
        'google_drive_folders',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('id_user', sa.UUID(), nullable=False),
        sa.Column('label', sa.String(length=100), nullable=False),
        sa.Column('drive_folder_id', sa.String(length=255), nullable=False),
        sa.Column('parent_folder_id', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['id_user'], ['users_arsip.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id_user', 'label', name='uq_gdrive_folders_user_label'),
    )
    op.create_index(op.f('ix_google_drive_folders_id_user'), 'google_drive_folders', ['id_user'], unique=False)

    op.create_table(
        'google_drive_files',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('id_user', sa.UUID(), nullable=False),
        sa.Column('id_dokumen', sa.UUID(), nullable=True),
        sa.Column('object_key', sa.String(length=500), nullable=False),
        sa.Column('drive_file_id', sa.String(length=255), nullable=True),
        sa.Column('drive_web_url', sa.Text(), nullable=True),
        sa.Column('folder_label', sa.String(length=100), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('synced_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['id_dokumen'], ['dokumen.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['id_user'], ['users_arsip.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id_user', 'object_key', name='uq_gdrive_files_user_object'),
    )
    op.create_index(op.f('ix_google_drive_files_id_user'), 'google_drive_files', ['id_user'], unique=False)
    op.create_index(op.f('ix_google_drive_files_id_dokumen'), 'google_drive_files', ['id_dokumen'], unique=False)
    op.create_index('ix_gdrive_files_user_status', 'google_drive_files', ['id_user', 'status'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_gdrive_files_user_status', table_name='google_drive_files')
    op.drop_index(op.f('ix_google_drive_files_id_dokumen'), table_name='google_drive_files')
    op.drop_index(op.f('ix_google_drive_files_id_user'), table_name='google_drive_files')
    op.drop_table('google_drive_files')

    op.drop_index(op.f('ix_google_drive_folders_id_user'), table_name='google_drive_folders')
    op.drop_table('google_drive_folders')

    op.drop_table('google_drive_tokens')
