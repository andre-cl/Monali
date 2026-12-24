-- Pacientes con sus fechas, que van en claro. `motivo`, en un sobre, es el de la solicitud ARCO.
CREATE TABLE paciente2 (
  uid TEXT PRIMARY KEY, sobre BLOB NOT NULL, alta INTEGER NOT NULL, archivado INTEGER,
  bloqueado INTEGER, motivo BLOB
) STRICT, WITHOUT ROWID;
INSERT INTO paciente2 SELECT p.uid, p.sobre, COALESCE(e.momento, 0), NULL, NULL, NULL FROM paciente p
  LEFT JOIN (SELECT objeto, MIN(momento) AS momento FROM evento WHERE accion = 'pacientes.alta' GROUP BY objeto) e
  ON e.objeto = p.uid;
DROP TABLE paciente;
ALTER TABLE paciente2 RENAME TO paciente;

-- Un expediente puede ser de varios pacientes (pareja, familia).
CREATE TABLE integrante (
  expediente TEXT NOT NULL REFERENCES expediente (uid), paciente TEXT NOT NULL REFERENCES paciente (uid),
  PRIMARY KEY (expediente, paciente)
) STRICT, WITHOUT ROWID;
INSERT INTO integrante SELECT uid, paciente FROM expediente;
CREATE INDEX integrante_paciente ON integrante (paciente);
CREATE TABLE expediente2 (uid TEXT PRIMARY KEY, creado INTEGER NOT NULL) STRICT, WITHOUT ROWID;
INSERT INTO expediente2 SELECT x.uid, COALESCE(e.momento, 0) FROM expediente x
  LEFT JOIN (SELECT objeto, MIN(momento) AS momento FROM evento WHERE accion = 'expedientes.alta' GROUP BY objeto) e
  ON e.objeto = x.uid;
DROP TABLE expediente;
ALTER TABLE expediente2 RENAME TO expediente;

-- Ya no es una sola nota por expediente.
CREATE TABLE nota2 (
  uid TEXT PRIMARY KEY, expediente TEXT NOT NULL REFERENCES expediente (uid),
  rev INTEGER NOT NULL, sobre BLOB NOT NULL
) STRICT;
INSERT INTO nota2 SELECT uid, expediente, rev, sobre FROM nota;
DROP TABLE nota;
ALTER TABLE nota2 RENAME TO nota;
CREATE INDEX nota_expediente ON nota (expediente);

-- Historia, diagnósticos, medicación… Guardar agrega una versión; las anteriores no se tocan. Sin `rowid`, que
-- sería otra forma de reemplazar una fila.
CREATE TABLE seccion (
  expediente TEXT NOT NULL REFERENCES expediente (uid), nombre TEXT NOT NULL, version INTEGER NOT NULL,
  fecha INTEGER NOT NULL, sobre BLOB NOT NULL,
  PRIMARY KEY (expediente, nombre, version)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER seccion_no_update BEFORE UPDATE ON seccion
BEGIN SELECT RAISE(ABORT, 'seccion es de solo insercion'); END;
CREATE TRIGGER seccion_no_delete BEFORE DELETE ON seccion
BEGIN SELECT RAISE(ABORT, 'seccion es de solo insercion'); END;
-- También cierra INSERT OR REPLACE, que borra sin avisarle al trigger de arriba.
CREATE TRIGGER seccion_en_orden BEFORE INSERT ON seccion
WHEN NEW.version IS NOT (
  SELECT COALESCE(MAX(version), 0) + 1 FROM seccion WHERE expediente = NEW.expediente AND nombre = NEW.nombre
)
BEGIN SELECT RAISE(ABORT, 'seccion es de solo insercion'); END;

-- El bloqueo por una solicitud ARCO no tiene vuelta atrás.
CREATE TRIGGER bloqueado_no_update BEFORE UPDATE ON paciente WHEN OLD.bloqueado IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'paciente bloqueado'); END;
CREATE TRIGGER bloqueado_no_delete BEFORE DELETE ON paciente WHEN OLD.bloqueado IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'paciente bloqueado'); END;
CREATE TRIGGER bloqueado_no_replace BEFORE INSERT ON paciente
WHEN EXISTS (SELECT 1 FROM paciente WHERE uid = NEW.uid AND bloqueado IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'paciente bloqueado'); END;
-- Otro paciente no puede tomar su lugar.
CREATE TRIGGER paciente_uid_fijo BEFORE UPDATE OF uid ON paciente
BEGIN SELECT RAISE(ABORT, 'el uid de un paciente no cambia'); END;

-- Un expediente nace con sus integrantes y nunca cambian: sacar a un bloqueado lo volvería a mostrar.
CREATE TRIGGER expediente_no_update BEFORE UPDATE ON expediente
BEGIN SELECT RAISE(ABORT, 'expediente es de solo insercion'); END;
CREATE TRIGGER expediente_no_delete BEFORE DELETE ON expediente
BEGIN SELECT RAISE(ABORT, 'expediente es de solo insercion'); END;
CREATE TRIGGER expediente_no_replace BEFORE INSERT ON expediente
WHEN EXISTS (SELECT 1 FROM expediente WHERE uid = NEW.uid)
BEGIN SELECT RAISE(ABORT, 'expediente es de solo insercion'); END;
CREATE TRIGGER integrante_no_update BEFORE UPDATE ON integrante
BEGIN SELECT RAISE(ABORT, 'integrante es de solo insercion'); END;
CREATE TRIGGER integrante_no_delete BEFORE DELETE ON integrante
BEGIN SELECT RAISE(ABORT, 'integrante es de solo insercion'); END;
-- La llave se guarda al final: con ella, el expediente ya está completo.
CREATE TRIGGER integrante_completo BEFORE INSERT ON integrante
WHEN EXISTS (SELECT 1 FROM llave_expediente WHERE expediente = NEW.expediente)
BEGIN SELECT RAISE(ABORT, 'integrante es de solo insercion'); END;

-- Lo que se puede ver. Con un solo paciente bloqueado, el expediente completo se oculta.
CREATE VIEW paciente_visible AS SELECT uid, sobre, alta, archivado FROM paciente WHERE bloqueado IS NULL;
CREATE VIEW expediente_visible AS SELECT uid, creado FROM expediente e WHERE NOT EXISTS (
  SELECT 1 FROM integrante v JOIN paciente p ON p.uid = v.paciente
  WHERE v.expediente = e.uid AND p.bloqueado IS NOT NULL
);
