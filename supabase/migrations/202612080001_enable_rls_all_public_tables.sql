-- Auralith is accessed only by its FastAPI backend over the database connection.
-- Browser clients must never reach application tables through PostgREST.
--
-- Every table created by an Alembic migration must get the same treatment as the
-- tables in the initial schema: RLS enabled and forced, with anon, authenticated and
-- PUBLIC grants removed. The API connects as a privileged role, so these statements
-- do not affect it. Run this file again after adding tables if you manage SQL by hand.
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
    -- The Alembic version table is read and written by the migration owner. RLS
    -- still blocks browser roles; FORCE is unnecessary and would break migrations
    -- on a database whose owner does not bypass RLS.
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

  -- Stop tables created later by this role from being granted to browser roles by
  -- Supabase's default privileges. RLS is still enabled above for current tables;
  -- this is the second barrier for future ones.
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
