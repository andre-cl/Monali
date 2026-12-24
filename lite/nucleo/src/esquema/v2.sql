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

-- Plantillas de nota. Las incluidas llevan su clave, que es pública; la de una propia va dentro del sobre, con el
-- resto. Cambiar una agrega una versión, y cada nota conserva la suya.
CREATE TABLE plantilla (uid TEXT PRIMARY KEY, incluida TEXT UNIQUE, archivada INTEGER) STRICT, WITHOUT ROWID;
CREATE TABLE version_plantilla (
  plantilla TEXT NOT NULL REFERENCES plantilla (uid), version INTEGER NOT NULL, creada INTEGER NOT NULL,
  sobre BLOB NOT NULL,
  PRIMARY KEY (plantilla, version)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER plantilla_fija BEFORE UPDATE OF uid, incluida ON plantilla
BEGIN SELECT RAISE(ABORT, 'una plantilla no se reemplaza'); END;
CREATE TRIGGER plantilla_no_delete BEFORE DELETE ON plantilla
BEGIN SELECT RAISE(ABORT, 'una plantilla no se borra'); END;
CREATE TRIGGER plantilla_no_replace BEFORE INSERT ON plantilla
WHEN EXISTS (SELECT 1 FROM plantilla WHERE uid = NEW.uid OR incluida = NEW.incluida)
BEGIN SELECT RAISE(ABORT, 'una plantilla no se reemplaza'); END;
CREATE TRIGGER version_plantilla_no_update BEFORE UPDATE ON version_plantilla
BEGIN SELECT RAISE(ABORT, 'version_plantilla es de solo insercion'); END;
CREATE TRIGGER version_plantilla_no_delete BEFORE DELETE ON version_plantilla
BEGIN SELECT RAISE(ABORT, 'version_plantilla es de solo insercion'); END;
CREATE TRIGGER version_plantilla_en_orden BEFORE INSERT ON version_plantilla
WHEN NEW.version IS NOT (
  SELECT COALESCE(MAX(version), 0) + 1 FROM version_plantilla WHERE plantilla = NEW.plantilla
)
BEGIN SELECT RAISE(ABORT, 'version_plantilla es de solo insercion'); END;

-- Las notas: varias por expediente. Las de antes, una por expediente y sin plantilla, las pasa `notas.rs`.
ALTER TABLE nota RENAME TO nota1;
CREATE TABLE nota (
  uid TEXT PRIMARY KEY, expediente TEXT NOT NULL REFERENCES expediente (uid),
  plantilla TEXT NOT NULL, version_plantilla INTEGER NOT NULL,
  rev INTEGER NOT NULL, sobre BLOB NOT NULL, con_alerta INTEGER NOT NULL,
  creada INTEGER NOT NULL, actualizada INTEGER NOT NULL,
  -- Al firmarla: cuándo, el resumen del sobre, la firma y la pública con que se comprueba.
  firmada INTEGER, sha256 BLOB, firma BLOB, publica BLOB,
  FOREIGN KEY (plantilla, version_plantilla) REFERENCES version_plantilla (plantilla, version),
  CHECK ((firmada IS NULL) + (sha256 IS NULL) + (firma IS NULL) + (publica IS NULL) IN (0, 4))
) STRICT, WITHOUT ROWID;
CREATE INDEX nota_expediente ON nota (expediente, firmada);
CREATE TRIGGER nota_firmada_no_update BEFORE UPDATE ON nota WHEN OLD.firmada IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'la nota ya esta firmada'); END;
CREATE TRIGGER nota_firmada_no_delete BEFORE DELETE ON nota WHEN OLD.firmada IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'la nota ya esta firmada'); END;
-- Tampoco un borrador cambia de lugar: podría tomar el de una firmada.
CREATE TRIGGER nota_fija BEFORE UPDATE OF uid, expediente ON nota
BEGIN SELECT RAISE(ABORT, 'una nota no cambia de lugar'); END;
CREATE TRIGGER nota_no_replace BEFORE INSERT ON nota WHEN EXISTS (SELECT 1 FROM nota WHERE uid = NEW.uid)
BEGIN SELECT RAISE(ABORT, 'una nota no se reemplaza'); END;

-- Lo que se le agrega a una nota ya firmada.
CREATE TABLE anexo (
  uid TEXT PRIMARY KEY, nota TEXT NOT NULL REFERENCES nota (uid), fecha INTEGER NOT NULL, sobre BLOB NOT NULL
) STRICT, WITHOUT ROWID;
CREATE INDEX anexo_nota ON anexo (nota);
CREATE TRIGGER anexo_no_update BEFORE UPDATE ON anexo
BEGIN SELECT RAISE(ABORT, 'anexo es de solo insercion'); END;
CREATE TRIGGER anexo_no_delete BEFORE DELETE ON anexo
BEGIN SELECT RAISE(ABORT, 'anexo es de solo insercion'); END;
CREATE TRIGGER anexo_no_replace BEFORE INSERT ON anexo WHEN EXISTS (SELECT 1 FROM anexo WHERE uid = NEW.uid)
BEGIN SELECT RAISE(ABORT, 'anexo es de solo insercion'); END;
CREATE TRIGGER anexo_de_firmada BEFORE INSERT ON anexo
WHEN NOT EXISTS (SELECT 1 FROM nota WHERE uid = NEW.nota AND firmada IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'un anexo va en una nota firmada'); END;

-- Archivos del expediente, de una nota o de un anexo, cifrados. Mientras se escribe un anexo, los suyos ya llevan
-- el uid que tendrá. `contenido` va al final y la tabla sí tiene `rowid`: así leer lo demás no lo toca (buscar en
-- una WITHOUT ROWID lee filas enteras).
CREATE TABLE adjunto (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, expediente TEXT NOT NULL REFERENCES expediente (uid), nota TEXT REFERENCES nota (uid),
  anexo TEXT, fecha INTEGER NOT NULL, archivado INTEGER,
  meta BLOB NOT NULL, firma BLOB NOT NULL, publica BLOB NOT NULL, contenido BLOB NOT NULL
) STRICT;
CREATE INDEX adjunto_expediente ON adjunto (expediente);
CREATE INDEX adjunto_nota ON adjunto (nota);
CREATE TRIGGER adjunto_fijo
BEFORE UPDATE OF uid, expediente, nota, anexo, fecha, meta, firma, publica, contenido ON adjunto
BEGIN SELECT RAISE(ABORT, 'un adjunto no cambia'); END;
-- Aparte: el trigger de arriba no ve `SET rowid`.
CREATE TRIGGER adjunto_id_fijo BEFORE UPDATE ON adjunto WHEN NEW.id IS NOT OLD.id
BEGIN SELECT RAISE(ABORT, 'un adjunto no cambia'); END;
-- Archivar no se deshace, y solo es para los que no son de una nota.
CREATE TRIGGER adjunto_archivado BEFORE UPDATE OF archivado ON adjunto
WHEN OLD.archivado IS NOT NULL OR NEW.archivado IS NULL OR OLD.nota IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'un adjunto no cambia'); END;
-- Solo se borra el de un borrador o el de un anexo que se está escribiendo.
CREATE TRIGGER adjunto_no_delete BEFORE DELETE ON adjunto
WHEN OLD.nota IS NULL OR EXISTS (SELECT 1 FROM anexo WHERE uid = OLD.anexo)
  OR OLD.anexo IS NULL AND EXISTS (SELECT 1 FROM nota WHERE uid = OLD.nota AND firmada IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'un adjunto no se borra'); END;
CREATE TRIGGER adjunto_no_replace BEFORE INSERT ON adjunto
WHEN EXISTS (SELECT 1 FROM adjunto WHERE uid = NEW.uid OR id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'un adjunto no se reemplaza'); END;
-- A una nota se le agrega antes de firmarla; a un anexo, antes de guardarlo.
CREATE TRIGGER adjunto_en_su_lugar BEFORE INSERT ON adjunto
WHEN NEW.anexo IS NOT NULL AND NEW.nota IS NULL
  OR EXISTS (SELECT 1 FROM anexo WHERE uid = NEW.anexo)
  OR NEW.nota IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM nota WHERE uid = NEW.nota AND expediente = NEW.expediente
      AND (firmada IS NOT NULL) = (NEW.anexo IS NOT NULL)
  )
BEGIN SELECT RAISE(ABORT, 'el adjunto no va ahi'); END;

-- Las tareas de un expediente: qué hay que hacer va en el sobre, y `rev` en su contexto.
CREATE TABLE tarea (
  uid TEXT PRIMARY KEY, expediente TEXT NOT NULL REFERENCES expediente (uid), rev INTEGER NOT NULL,
  sobre BLOB NOT NULL, fecha_limite TEXT, estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'hecha', 'cancelada')),
  creada INTEGER NOT NULL, actualizada INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
CREATE INDEX tarea_expediente ON tarea (expediente);
CREATE TRIGGER tarea_fija BEFORE UPDATE OF uid, expediente ON tarea
BEGIN SELECT RAISE(ABORT, 'una tarea no cambia de lugar'); END;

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

-- Lo que se está escribiendo en una sección o en un anexo y todavía no se guarda, por si el programa se cae.
-- `lugar`: el nombre de la sección, o `anexo:` y el uid de la nota.
CREATE TABLE borrador (
  expediente TEXT NOT NULL REFERENCES expediente (uid), lugar TEXT NOT NULL, sobre BLOB NOT NULL,
  PRIMARY KEY (expediente, lugar)
) STRICT, WITHOUT ROWID;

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
