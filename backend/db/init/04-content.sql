-- Disposable PG17 container only. T4 owners cannot log in or bypass RLS.
CREATE ROLE staff_lookup NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE staff_provisioner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE content_writer NOLOGIN NOINHERIT NOBYPASSRLS;
GRANT staff_lookup, staff_provisioner, content_writer TO migrator
    WITH SET TRUE, INHERIT FALSE, ADMIN FALSE;
GRANT USAGE ON SCHEMA extensions TO content_writer;
GRANT USAGE ON TYPE extensions.vector TO content_writer;
