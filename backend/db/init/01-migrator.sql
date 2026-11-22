-- Local and CI test database only. Proposal P6, approved 2026-11-22.
-- T1 creates a `migrator` login role that owns the application schema and has
-- no other grants. T2 defines every runtime role and may replace this.
-- Synthetic test password for a throwaway container.
CREATE ROLE migrator LOGIN PASSWORD 'migrator';
CREATE SCHEMA app AUTHORIZATION migrator;
