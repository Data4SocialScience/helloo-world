-- Disposable PG17 container only. Runs after 01-migrator.sql as postgres.
CREATE ROLE app_runtime NOLOGIN;
CREATE ROLE worker_runtime NOLOGIN;
CREATE ROLE staff_runtime NOLOGIN;
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
CREATE ROLE t2_purge NOLOGIN;

CREATE SCHEMA extensions;
CREATE EXTENSION vector WITH SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO migrator, app_runtime, staff_runtime;
GRANT USAGE ON TYPE extensions.vector TO migrator, app_runtime, staff_runtime;
CREATE SCHEMA family AUTHORIZATION migrator;
CREATE SCHEMA content AUTHORIZATION migrator;
CREATE SCHEMA ops AUTHORIZATION migrator;
REVOKE CREATE, TEMPORARY ON DATABASE parvarish_test
    FROM app_runtime, worker_runtime, staff_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE migrator REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE migrator REVOKE USAGE ON TYPES FROM PUBLIC;
