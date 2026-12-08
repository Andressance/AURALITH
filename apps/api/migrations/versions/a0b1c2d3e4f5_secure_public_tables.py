"""Force RLS on public application tables

Revision ID: a0b1c2d3e4f5
Revises: f8a9b0c1d2e3
Create Date: 2026-12-08
"""

from alembic import op

revision = "a0b1c2d3e4f5"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None

# Kept in sync with supabase/migrations/202612080001_enable_rls_all_public_tables.sql.
SECURE_PUBLIC_TABLES = """
do $auralith_rls$
declare
  relation record;
begin
  for relation in
    select c.relname
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'r'
  loop
    execute format('alter table public.%I enable row level security', relation.relname);
    if relation.relname <> 'alembic_version' then
      execute format('alter table public.%I force row level security', relation.relname);
    end if;
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all privileges on table public.%I from anon', relation.relname);
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format(
        'revoke all privileges on table public.%I from authenticated',
        relation.relname
      );
    end if;
    execute format('revoke all privileges on table public.%I from public', relation.relname);
  end loop;

  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'alter default privileges in schema public revoke all on tables from anon';
    execute 'alter default privileges in schema public revoke all on sequences from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'alter default privileges in schema public revoke all on tables from authenticated';
    execute 'alter default privileges in schema public revoke all on sequences from authenticated';
  end if;
end
$auralith_rls$;
"""


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(SECURE_PUBLIC_TABLES)


def downgrade() -> None:
    # Deliberately irreversible: disabling RLS or restoring anon/authenticated
    # grants would publish every account, session and library row again.
    pass
