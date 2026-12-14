"""Revoke browser grants on public sequences and new routines

Revision ID: a0b1c2d3e4f6
Revises: a0b1c2d3e4f5
Create Date: 2026-12-14
"""

from alembic import op

revision = "a0b1c2d3e4f6"
down_revision = "a0b1c2d3e4f5"
branch_labels = None
depends_on = None

# Kept in sync with supabase/migrations/202612140001_lock_public_sequences_and_routines.sql.
LOCK_PUBLIC_SEQUENCES_AND_ROUTINES = """
do $auralith_lockdown$
declare
  relation record;
  routine_row record;
  owner_role text;
  grantee_role text;
begin
  -- Sequences are not reachable through PostgREST, but nextval/currval/setval
  -- must not be granted to browser roles either. The RLS migration only covered
  -- tables and default privileges, so sequences created before it kept the
  -- grants Supabase hands out.
  for relation in
    select c.relname
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'S'
  loop
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format(
        'revoke all privileges on sequence public.%I from anon',
        relation.relname
      );
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format(
        'revoke all privileges on sequence public.%I from authenticated',
        relation.relname
      );
    end if;
    execute format(
      'revoke all privileges on sequence public.%I from public',
      relation.relname
    );
  end loop;

  -- PostgreSQL grants EXECUTE on new functions to PUBLIC. Functions that the
  -- backend does not need to expose must lose it for browser roles too.
  for routine_row in
    select p.proname as name,
           pg_get_function_identity_arguments(p.oid) as arguments
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public'
  loop
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format(
        'revoke all privileges on routine public.%I(%s) from anon',
        routine_row.name,
        routine_row.arguments
      );
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format(
        'revoke all privileges on routine public.%I(%s) from authenticated',
        routine_row.name,
        routine_row.arguments
      );
    end if;
    execute format(
      'revoke all privileges on routine public.%I(%s) from public',
      routine_row.name,
      routine_row.arguments
    );
  end loop;

  -- Supabase's own default privileges belong to supabase_admin, not to the role
  -- that runs the migrations. Cover every owner this role may change; an owner
  -- it cannot change is reported and skipped instead of failing the migration.
  for owner_role in
    select r.rolname
    from pg_roles r
    where r.rolname in ('postgres', 'supabase_admin')
  loop
    if not pg_has_role(current_user, owner_role, 'MEMBER') then
      raise notice 'Skipping default privileges of role %: not a member', owner_role;
      continue;
    end if;

    execute format(
      'alter default privileges for role %I in schema public revoke all on tables from public',
      owner_role
    );
    execute format(
      'alter default privileges for role %I in schema public revoke all on sequences from public',
      owner_role
    );
    execute format(
      'alter default privileges for role %I in schema public revoke all on functions from public',
      owner_role
    );

    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format(
        'alter default privileges for role %I in schema public revoke all on tables from anon',
        owner_role
      );
      execute format(
        'alter default privileges for role %I in schema public revoke all on sequences from anon',
        owner_role
      );
      execute format(
        'alter default privileges for role %I in schema public revoke all on functions from anon',
        owner_role
      );
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format(
        'alter default privileges for role %I in schema public revoke all on tables from authenticated',
        owner_role
      );
      execute format(
        'alter default privileges for role %I in schema public revoke all on sequences from authenticated',
        owner_role
      );
      execute format(
        'alter default privileges for role %I in schema public revoke all on functions from authenticated',
        owner_role
      );
    end if;

    -- Keep the backend roles on defaults so a table, sequence or function created
    -- later stays usable by the API and by service_role. Browser roles are gone
    -- from every object type. PUBLIC stays on functions: its EXECUTE grant is
    -- built in and default privileges can only add grants, not remove it.
    for grantee_role in
      select r.rolname
      from pg_roles r
      where r.rolname in ('postgres', 'service_role', 'supabase_admin')
    loop
      execute format(
        'alter default privileges for role %I in schema public grant all on tables to %I',
        owner_role,
        grantee_role
      );
      execute format(
        'alter default privileges for role %I in schema public grant all on sequences to %I',
        owner_role,
        grantee_role
      );
      execute format(
        'alter default privileges for role %I in schema public grant execute on functions to %I',
        owner_role,
        grantee_role
      );
    end loop;
  end loop;
end
$auralith_lockdown$;
"""


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(LOCK_PUBLIC_SEQUENCES_AND_ROUTINES)


def downgrade() -> None:
    # Deliberately irreversible: handing nextval, EXECUTE or default grants back
    # to anon and authenticated would reopen what the RLS migration closed.
    pass
