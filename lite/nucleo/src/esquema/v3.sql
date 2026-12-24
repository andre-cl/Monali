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
-- Lo que se cobró por una completada ya no cambia. Ninguna se borra: se cancela.
CREATE TRIGGER cita_completada BEFORE UPDATE ON cita WHEN OLD.estado = 'completada'
BEGIN SELECT RAISE(ABORT, 'una cita completada no cambia'); END;
CREATE TRIGGER cita_no_delete BEFORE DELETE ON cita BEGIN SELECT RAISE(ABORT, 'una cita no se borra'); END;

-- Anticipos y pagos. `monto`, en centavos; `pagado` y `anulado`, en segundos UTC. Uno equivocado se anula, y su número
-- de recibo no vuelve a usarse: el siguiente siempre es mayor que todos.
CREATE TABLE pago (
  uid TEXT PRIMARY KEY, numero INTEGER NOT NULL UNIQUE CHECK (numero BETWEEN 1 AND 2147483647),
  cita TEXT NOT NULL REFERENCES cita (uid), monto INTEGER NOT NULL CHECK (monto BETWEEN 1 AND 9999999999),
  tipo TEXT NOT NULL CHECK (tipo IN ('anticipo', 'pago')),
  metodo TEXT NOT NULL CHECK (metodo IN ('efectivo', 'transferencia', 'tarjeta', 'otro')),
  pagado INTEGER NOT NULL, anulado INTEGER
) STRICT, WITHOUT ROWID;
CREATE INDEX pago_cita ON pago (cita);
CREATE INDEX pago_pagado ON pago (pagado);
CREATE TRIGGER pago_no_replace BEFORE INSERT ON pago
WHEN NEW.numero <= (SELECT max(numero) FROM pago) OR EXISTS (SELECT 1 FROM pago WHERE uid = NEW.uid)
BEGIN SELECT RAISE(ABORT, 'un número de recibo no se repite'); END;
CREATE TRIGGER pago_fijo BEFORE UPDATE ON pago
WHEN OLD.anulado IS NOT NULL OR NEW.anulado IS NULL
  OR (NEW.uid, NEW.numero, NEW.cita, NEW.monto, NEW.tipo, NEW.metodo, NEW.pagado)
    IS NOT (OLD.uid, OLD.numero, OLD.cita, OLD.monto, OLD.tipo, OLD.metodo, OLD.pagado)
BEGIN SELECT RAISE(ABORT, 'un pago solo se anula, y una vez'); END;
CREATE TRIGGER pago_no_delete BEFORE DELETE ON pago BEGIN SELECT RAISE(ABORT, 'un pago no se borra'); END;

-- Gastos: el concepto y la categoría van en el sobre. Uno mensual se repite el mismo día de cada mes, hasta `hasta`
-- incluido.
CREATE TABLE gasto (
  uid TEXT PRIMARY KEY, fecha TEXT NOT NULL, monto INTEGER NOT NULL CHECK (monto BETWEEN 1 AND 9999999999),
  mensual INTEGER NOT NULL CHECK (mensual IN (0, 1)), hasta TEXT, sobre BLOB NOT NULL,
  CHECK (hasta IS NULL OR (mensual = 1 AND hasta >= fecha))
) STRICT, WITHOUT ROWID;
