-- Completes supabase/migrations/202612080001_enable_rls_all_public_tables.sql.
--
-- That migration covered tables and revoked default privileges for the role that
-- ran it. Three gaps remained on a Supabase database:
--   1. Sequences in `public` kept grants for anon and authenticated.
--   2. The project's default privileges are owned by supabase_admin, so its
--      tables and sequences were still granted to the browser roles by default.
--   3. Functions in `public` kept EXECUTE for PUBLIC, anon and authenticated.
--
-- This file closes all three for existing objects and stops tables and sequences
-- created later from being granted again. PostgreSQL cannot remove the built-in
-- EXECUTE that PUBLIC gets on every new function, so re-run this file after a
-- migration that adds functions. It is idempotent. The API connects as a
-- privileged role, so it is not affected. Run it as `postgres` (or another
-- superuser) so the statements that change supabase_admin's defaults are allowed.
do $auralith_lockdown$
declare
  relation record;
  routine_row record;
  owner_role text;
  grantee_role text;
begin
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
