-- Quien usa Lite. `clave` y `kit` envuelven, cada una, la llave de la bóveda; esa envuelve la privada.
CREATE TABLE cuenta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  uid TEXT NOT NULL,
  sal BLOB NOT NULL, ops INTEGER NOT NULL, mem INTEGER NOT NULL,
  clave BLOB NOT NULL, kit BLOB NOT NULL, privada BLOB NOT NULL
) STRICT;
-- El perfil y las preferencias, cada uno en un sobre.
CREATE TABLE ajuste (nombre TEXT PRIMARY KEY, sobre BLOB NOT NULL) STRICT;

CREATE TABLE paciente (uid TEXT PRIMARY KEY, sobre BLOB NOT NULL) STRICT;
CREATE TABLE expediente (
  uid TEXT PRIMARY KEY, paciente TEXT NOT NULL REFERENCES paciente (uid)
) STRICT;
CREATE INDEX expediente_paciente ON expediente (paciente);
CREATE TABLE llave_expediente (
  expediente TEXT NOT NULL REFERENCES expediente (uid), version INTEGER NOT NULL, sobre BLOB NOT NULL,
  PRIMARY KEY (expediente, version)
) STRICT;
CREATE TABLE nota (
  uid TEXT PRIMARY KEY, expediente TEXT NOT NULL UNIQUE REFERENCES expediente (uid),
  rev INTEGER NOT NULL, sobre BLOB NOT NULL
) STRICT;
CREATE TABLE cita (
  uid TEXT PRIMARY KEY, paciente TEXT NOT NULL REFERENCES paciente (uid),
  inicio INTEGER NOT NULL, fin INTEGER NOT NULL, CHECK (fin > inicio)
) STRICT;
CREATE INDEX cita_inicio ON cita (inicio);

-- La bitácora: solo se agrega, y en orden. Cada hash cubre el anterior.
CREATE TABLE evento (
  id INTEGER PRIMARY KEY, momento INTEGER NOT NULL, accion TEXT NOT NULL, objeto TEXT NOT NULL,
  datos TEXT NOT NULL, hash BLOB NOT NULL
) STRICT;
CREATE TRIGGER evento_no_update BEFORE UPDATE ON evento
BEGIN SELECT RAISE(ABORT, 'evento es de solo insercion'); END;
CREATE TRIGGER evento_no_delete BEFORE DELETE ON evento
BEGIN SELECT RAISE(ABORT, 'evento es de solo insercion'); END;
-- También cierra INSERT OR REPLACE, que borra sin avisarle al trigger de arriba.
CREATE TRIGGER evento_en_orden BEFORE INSERT ON evento
WHEN NEW.id IS NOT (SELECT COALESCE(MAX(id), 0) + 1 FROM evento)
BEGIN SELECT RAISE(ABORT, 'evento es de solo insercion'); END;
