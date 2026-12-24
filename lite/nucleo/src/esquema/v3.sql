-- Tipos de cita y consultorios con sus salas: nombre, precio y lo demás van en el sobre.
CREATE TABLE tipo (uid TEXT PRIMARY KEY, sobre BLOB NOT NULL) STRICT, WITHOUT ROWID;
CREATE TABLE consultorio (uid TEXT PRIMARY KEY, sobre BLOB NOT NULL) STRICT, WITHOUT ROWID;
CREATE TABLE sala (
  uid TEXT PRIMARY KEY, consultorio TEXT NOT NULL REFERENCES consultorio (uid), sobre BLOB NOT NULL
) STRICT, WITHOUT ROWID;

-- Días libres (`bloqueo`) y horario extra. El horario de cada semana es un ajuste.
CREATE TABLE excepcion (
  uid TEXT PRIMARY KEY, inicio INTEGER NOT NULL, fin INTEGER NOT NULL,
  clase TEXT NOT NULL CHECK (clase IN ('bloqueo', 'extra')), CHECK (fin > inicio)
) STRICT, WITHOUT ROWID;

-- Las citas de antes no tenían tipo ni estado. Quedan con uno que se crea para ellas; su sobre lo cifra `citas.rs`.
ALTER TABLE cita RENAME TO cita1;
INSERT INTO tipo SELECT '5e510000-0000-4000-8000-000000000001', x'' WHERE EXISTS (SELECT 1 FROM cita1);
-- `inicio` y `fin`, en segundos UTC. `serie` es la misma en todas las que se agendaron juntas. `precio`, en centavos,
-- se congela al completarla.
CREATE TABLE cita (
  uid TEXT PRIMARY KEY, paciente TEXT NOT NULL REFERENCES paciente (uid), tipo TEXT NOT NULL REFERENCES tipo (uid),
  sala TEXT REFERENCES sala (uid), serie TEXT, inicio INTEGER NOT NULL, fin INTEGER NOT NULL,
  estado TEXT NOT NULL CHECK (estado IN ('solicitada', 'confirmada', 'cancelada', 'no_asistio', 'completada')),
  precio INTEGER CHECK (precio >= 0),
  CHECK (fin > inicio), CHECK ((estado = 'completada') = (precio IS NOT NULL))
) STRICT, WITHOUT ROWID;
INSERT INTO cita SELECT c.uid, c.paciente, t.uid, NULL, NULL, c.inicio, c.fin, 'solicitada', NULL FROM cita1 c, tipo t;
DROP TABLE cita1;
CREATE INDEX cita_inicio ON cita (inicio);
CREATE INDEX cita_paciente ON cita (paciente);
CREATE INDEX cita_sala ON cita (sala);
CREATE INDEX cita_serie ON cita (serie);
-- Una sola persona atiende: dos citas activas a la misma hora no caben, tampoco en salas distintas. Van después de
-- pasar las de antes: si dos ya se encimaban, se conservan así.
CREATE TRIGGER cita_sin_choque_insert BEFORE INSERT ON cita
WHEN NEW.estado <> 'cancelada' AND EXISTS (
  SELECT 1 FROM cita WHERE estado <> 'cancelada' AND inicio < NEW.fin AND fin > NEW.inicio
)
BEGIN SELECT RAISE(ABORT, 'la cita se encima con otra'); END;
CREATE TRIGGER cita_sin_choque_update BEFORE UPDATE ON cita
WHEN NEW.estado <> 'cancelada' AND EXISTS (
  SELECT 1 FROM cita WHERE uid <> OLD.uid AND estado <> 'cancelada' AND inicio < NEW.fin AND fin > NEW.inicio
)
BEGIN SELECT RAISE(ABORT, 'la cita se encima con otra'); END;
CREATE TRIGGER cita_fija BEFORE UPDATE OF uid, paciente, tipo, serie ON cita
BEGIN SELECT RAISE(ABORT, 'una cita no cambia de paciente'); END;
CREATE TRIGGER cita_no_replace BEFORE INSERT ON cita WHEN EXISTS (SELECT 1 FROM cita WHERE uid = NEW.uid)
BEGIN SELECT RAISE(ABORT, 'una cita no se reemplaza'); END;
