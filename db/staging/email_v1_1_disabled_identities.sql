-- Staging only. Prepare disabled, privilege-free identities; never activate here.
DO $$ BEGIN
 IF current_user <> 'postgres' OR current_database() <> 'postgres'
 OR current_setting('server_version_num')::int NOT BETWEEN 170000 AND 179999
 OR to_regclass('lavlah_email.queue') IS NULL
 OR current_setting('max_prepared_transactions')::int <> 0
 THEN RAISE EXCEPTION 'unexpected staging database'; END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname IN ('lavlah_email_staging_worker','lavlah_email_staging_enqueue'))
 THEN RAISE EXCEPTION 'staging identities already exist'; END IF;
END $$;
CREATE ROLE lavlah_email_staging_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1;
CREATE ROLE lavlah_email_staging_enqueue NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1;
ALTER ROLE lavlah_email_staging_worker IN DATABASE postgres SET statement_timeout='5s';
ALTER ROLE lavlah_email_staging_worker IN DATABASE postgres SET lock_timeout='2s';
ALTER ROLE lavlah_email_staging_worker IN DATABASE postgres SET idle_in_transaction_session_timeout='5s';
ALTER ROLE lavlah_email_staging_worker IN DATABASE postgres SET transaction_timeout='15s';
ALTER ROLE lavlah_email_staging_enqueue IN DATABASE postgres SET statement_timeout='5s';
ALTER ROLE lavlah_email_staging_enqueue IN DATABASE postgres SET lock_timeout='2s';
ALTER ROLE lavlah_email_staging_enqueue IN DATABASE postgres SET idle_in_transaction_session_timeout='5s';
ALTER ROLE lavlah_email_staging_enqueue IN DATABASE postgres SET transaction_timeout='15s';
DO $$ BEGIN
 IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('lavlah_email_staging_worker','lavlah_email_staging_enqueue') AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolreplication AND NOT rolinherit AND rolconnlimit=1)<>2
 OR EXISTS (SELECT FROM pg_roles r WHERE r.rolname IN ('lavlah_email_staging_worker','lavlah_email_staging_enqueue') AND (has_schema_privilege(r.oid,'lavlah_email','USAGE') OR has_schema_privilege(r.oid,'lavlah','USAGE') OR pg_has_role(r.oid,'lavlah_email_worker','MEMBER') OR pg_has_role(r.oid,'lavlah_email_enqueue','MEMBER') OR pg_has_role(r.oid,'lavlah_email_owner','MEMBER') OR has_function_privilege(r.oid,'lavlah_email.claim()','EXECUTE') OR has_function_privilege(r.oid,'lavlah_email.enqueue(uuid)','EXECUTE')))
 THEN RAISE EXCEPTION 'unsafe staging identity'; END IF;
END $$;
