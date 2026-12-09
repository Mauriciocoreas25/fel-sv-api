-- Crea la base de datos separada para el Portal SaaS Django (usuarios, roles y sesiones)
-- manteniendo el motor FEL (felsv_core) desacoplado en su propia base de datos.
SELECT 'CREATE DATABASE felsv_portal'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'felsv_portal')\gexec
