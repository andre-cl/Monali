//! Los expedientes de cada paciente y sus secciones: historia, diagnósticos, medicación… Las reglas son las de
//! `backend/apps/records/api.py`. Guardar una sección agrega una versión; la base no deja tocar las anteriores.

use std::collections::{BTreeMap, BTreeSet};

use rusqlite::{OptionalExtension, params};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::base::{Boveda, ahora, llave};
use crate::bitacora::Accion;
use crate::cie::Diagnostico;
use crate::expediente::{LlaveExpediente, Parte};
use crate::llaves::Uid;
use crate::{Error, Resultado, sobre};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Seccion {
    Historia,
    Diagnosticos,
    Medicacion,
    Contactos,
    Siguiente,
}

impl Seccion {
    /// En este orden van también en la bitácora, por número.
    pub const TODAS: [Self; 5] =
        [Self::Historia, Self::Diagnosticos, Self::Medicacion, Self::Contactos, Self::Siguiente];

    /// El de Monali: entra en el contexto del sobre.
    pub fn nombre(self) -> &'static str {
        match self {
            Self::Historia => "historia",
            Self::Diagnosticos => "diagnosticos",
            Self::Medicacion => "medicacion",
            Self::Contactos => "contactos_emergencia",
            Self::Siguiente => "siguiente_sesion",
        }
    }
}

/// Lo que dice una sección. `diagnosticos` solo se guarda en la suya.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Contenido {
    pub texto: String,
    pub diagnosticos: Vec<Diagnostico>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Version {
    pub numero: u32,
    /// Milisegundos UTC.
    pub fecha: i64,
    pub contenido: Contenido,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Expediente {
    pub uid: String,
    pub creado: i64,
    /// Más de uno si es de pareja o familia.
    pub pacientes: Vec<String>,
    pub notas: i64,
    /// La última nota firmada trae una alerta de su plantilla.
    pub alerta: bool,
}

pub(crate) fn contexto_llave(expediente: &Uid, version: u32) -> String {
    format!("lite:llave:{expediente}:{version}")
}

impl Boveda {
    /// Abre la ficha: los expedientes del paciente, del más viejo al más nuevo. Queda en la bitácora.
    pub fn ver_paciente(&self, paciente: &str) -> Resultado<Vec<Expediente>> {
        self.juntos(|| {
            self.debe_verse(paciente)?;
            self.registrar(Accion::PacienteVer, paciente, &[])?;
            let mut consulta = self.con.prepare(
                "SELECT e.uid FROM expediente_visible e JOIN integrante v ON v.expediente = e.uid
                 WHERE v.paciente = ? ORDER BY e.creado, e.uid",
            )?;
            let uids = consulta.query_map([paciente], |f| f.get(0))?.collect::<Result<Vec<String>, _>>()?;
            uids.iter().map(|uid| self.expediente(uid)).collect()
        })
    }

    fn debe_verse(&self, paciente: &str) -> Resultado<()> {
        let consulta = "SELECT EXISTS (SELECT 1 FROM paciente_visible WHERE uid = ?)";
        let esta: bool = self.con.query_row(consulta, [paciente], |f| f.get(0))?;
        if esta { Ok(()) } else { Err(Error::NoEsta) }
    }

    fn expediente(&self, uid: &str) -> Resultado<Expediente> {
        let consulta = "SELECT creado, (SELECT COUNT(*) FROM nota WHERE expediente = e.uid),
                        COALESCE((SELECT con_alerta FROM nota WHERE expediente = e.uid AND firmada IS NOT NULL
                                  ORDER BY firmada DESC, uid LIMIT 1), 0)
                        FROM expediente_visible e WHERE uid = ?";
        let fila =
            self.con.query_row(consulta, [uid], |f| Ok((f.get(0)?, f.get(1)?, f.get(2)?))).optional()?;
        let (creado, notas, alerta) = fila.ok_or(Error::NoEsta)?;
        let mut consulta = self.con.prepare("SELECT paciente FROM integrante WHERE expediente = ?")?;
        let pacientes = consulta.query_map([uid], |f| f.get(0))?.collect::<Result<_, _>>()?;
        Ok(Expediente { uid: uid.into(), creado, pacientes, notas, alerta })
    }

    /// Uno nuevo. Cada paciente tiene a lo más uno individual; de pareja o familia, los que hagan falta.
    pub fn nuevo_expediente(&self, pacientes: &[&str]) -> Resultado<String> {
        let pacientes: BTreeSet<_> = pacientes.iter().copied().collect();
        self.juntos(|| {
            pacientes.iter().try_for_each(|p| self.debe_verse(p))?;
            let primero = pacientes.first().ok_or(Error::NoEsta)?;
            let consulta = "SELECT EXISTS (
                SELECT 1 FROM expediente_visible e JOIN integrante v ON v.expediente = e.uid
                WHERE v.paciente = ? AND 1 = (SELECT COUNT(*) FROM integrante WHERE expediente = e.uid))";
            if pacientes.len() == 1 && self.con.query_row(consulta, [primero], |f| f.get(0))? {
                return Err(Error::Dato("expediente_repetido"));
            }
            let uid = Uid::nuevo();
            let llave = LlaveExpediente::nueva(uid.clone());
            let sobre = self.cifrar(llave.llave(), &contexto_llave(&uid, 1));
            let uid = uid.to_string();
            self.con.execute("INSERT INTO expediente VALUES (?, ?)", params![uid, ahora()])?;
            for p in &pacientes {
                self.con.execute("INSERT INTO integrante VALUES (?, ?)", [&uid, *p])?;
            }
            self.con.execute("INSERT INTO llave_expediente VALUES (?, 1, ?)", params![uid, sobre])?;
            self.registrar(Accion::ExpedienteAlta, &uid, &[("pacientes", pacientes.len() as i64)])?;
            Ok(uid)
        })
    }

    /// El uid y la llave más reciente de un expediente que se puede ver.
    pub(crate) fn llave_de(&self, expediente: &str) -> Resultado<(Uid, LlaveExpediente)> {
        let fila = self.con.query_row(
            "SELECT l.version, l.sobre FROM expediente_visible e JOIN llave_expediente l ON l.expediente = e.uid
             WHERE e.uid = ? ORDER BY l.version DESC LIMIT 1",
            [expediente],
            |f| Ok((f.get(0)?, f.get::<_, Vec<u8>>(1)?)),
        );
        let (version, sobre) = fila.optional()?.ok_or(Error::NoEsta)?;
        let uid = Uid::leer(expediente).ok_or(Error::Cripto("formato"))?;
        let llave = llave(sobre::abrir(&self.llave, &sobre, &contexto_llave(&uid, version))?)?;
        Ok((uid.clone(), LlaveExpediente::de(uid, version, llave)))
    }

    /// Abre un expediente: de quién es y la última versión de cada sección. Queda en la bitácora.
    pub fn ver_expediente(&self, uid: &str) -> Resultado<(Expediente, BTreeMap<Seccion, Version>)> {
        self.juntos(|| {
            let (expediente, llave) = (self.expediente(uid)?, self.llave_de(uid)?.1);
            self.registrar(Accion::ExpedienteVer, uid, &[])?;
            let mut secciones = BTreeMap::new();
            for s in Seccion::TODAS {
                if let Some(version) = self.leer_seccion(uid, &llave, s, None)? {
                    secciones.insert(s, version);
                }
            }
            Ok((expediente, secciones))
        })
    }

    /// La versión `numero` de una sección, o la última.
    fn leer_seccion(
        &self,
        expediente: &str,
        llave: &LlaveExpediente,
        seccion: Seccion,
        numero: Option<u32>,
    ) -> Resultado<Option<Version>> {
        let nombre = seccion.nombre();
        let fila = self.con.query_row(
            "SELECT version, fecha, sobre FROM seccion
             WHERE expediente = ?1 AND nombre = ?2 AND version = COALESCE(?3, version)
             ORDER BY version DESC LIMIT 1",
            params![expediente, nombre, numero],
            |f| Ok((f.get(0)?, f.get(1)?, f.get::<_, Vec<u8>>(2)?)),
        );
        let Some((version, fecha, sobre)) = fila.optional()? else { return Ok(None) };
        let contenido = llave.abrir_json(Parte::Seccion { nombre, version }, &sobre)?;
        Ok(Some(Version { numero: version, fecha, contenido }))
    }

    /// Número y fecha de cada versión, de la más nueva a la más vieja.
    pub fn versiones(&self, expediente: &str, seccion: Seccion) -> Resultado<Vec<(u32, i64)>> {
        let mut consulta = self.con.prepare(
            "SELECT s.version, s.fecha FROM seccion s JOIN expediente_visible e ON e.uid = s.expediente
             WHERE s.expediente = ? AND s.nombre = ? ORDER BY s.version DESC",
        )?;
        let filas = consulta.query_map([expediente, seccion.nombre()], |f| Ok((f.get(0)?, f.get(1)?)))?;
        Ok(filas.collect::<Result<_, _>>()?)
    }

    /// Consulta una versión anterior. Queda en la bitácora.
    pub fn version(&self, expediente: &str, seccion: Seccion, numero: u32) -> Resultado<Version> {
        self.juntos(|| {
            let llave = self.llave_de(expediente)?.1;
            let version =
                self.leer_seccion(expediente, &llave, seccion, Some(numero))?.ok_or(Error::NoEsta)?;
            let datos = [("seccion", seccion as i64), ("version", numero.into())];
            self.registrar(Accion::ExpedienteHistorial, expediente, &datos)?;
            Ok(version)
        })
    }

    /// Agrega una versión. Si dice lo mismo que la última no guarda nada, y devuelve esa.
    pub fn guardar_seccion(
        &self,
        expediente: &str,
        seccion: Seccion,
        nuevo: &Contenido,
    ) -> Resultado<Version> {
        self.juntos(|| {
            let llave = self.llave_de(expediente)?.1;
            self.quitar_borrador(expediente, seccion)?;
            let ultima = self.leer_seccion(expediente, &llave, seccion, None)?;
            let numero = ultima.as_ref().map_or(0, |v| v.numero) + 1;
            if let Some(ultima) = ultima.filter(|v| v.contenido == *nuevo) {
                return Ok(ultima);
            }
            let (nombre, fecha) = (seccion.nombre(), ahora());
            let datos = match seccion {
                Seccion::Diagnosticos => json!({ "diagnosticos": nuevo.diagnosticos, "texto": nuevo.texto }),
                _ => json!({ "texto": nuevo.texto }),
            };
            let sobre = llave.cifrar_json(Parte::Seccion { nombre, version: numero }, &datos)?;
            self.con.execute(
                "INSERT INTO seccion VALUES (?, ?, ?, ?, ?)",
                params![expediente, nombre, numero, fecha, sobre],
            )?;
            let datos = [("seccion", seccion as i64), ("version", numero.into())];
            self.registrar(Accion::ExpedienteSeccion, expediente, &datos)?;
            Ok(Version { numero, fecha, contenido: nuevo.clone() })
        })
    }

    /// Aparta lo que se lleva escrito en un lugar del expediente, por si el programa se cae.
    pub(crate) fn apartar(&self, expediente: &str, lugar: &str, dato: &impl Serialize) -> Resultado<()> {
        let sobre = self.llave_de(expediente)?.1.cifrar_json(Parte::Borrador { lugar }, dato)?;
        self.con.execute(
            "INSERT INTO borrador VALUES (?1, ?2, ?3) ON CONFLICT DO UPDATE SET sobre = ?3",
            params![expediente, lugar, sobre],
        )?;
        Ok(())
    }

    pub(crate) fn apartado<T: DeserializeOwned>(
        &self,
        expediente: &str,
        lugar: &str,
    ) -> Resultado<Option<T>> {
        let llave = self.llave_de(expediente)?.1;
        let consulta = "SELECT sobre FROM borrador WHERE expediente = ? AND lugar = ?";
        let sobre =
            self.con.query_row(consulta, [expediente, lugar], |f| f.get::<_, Vec<u8>>(0)).optional()?;
        sobre.map(|s| llave.abrir_json(Parte::Borrador { lugar }, &s)).transpose()
    }

    pub(crate) fn soltar(&self, expediente: &str, lugar: &str) -> Resultado<()> {
        self.llave_de(expediente)?; // de uno bloqueado no se toca nada
        self.con.execute("DELETE FROM borrador WHERE expediente = ? AND lugar = ?", [expediente, lugar])?;
        Ok(())
    }

    /// Aparta lo que se lleva escrito en una sección, sin crear una versión.
    pub fn guardar_borrador(&self, expediente: &str, seccion: Seccion, texto: &Contenido) -> Resultado<()> {
        self.juntos(|| {
            self.apartar(expediente, seccion.nombre(), texto)?;
            self.registrar(Accion::ExpedienteBorrador, expediente, &[("seccion", seccion as i64)])
        })
    }

    /// Lo que quedó apartado de una sección, si hay algo. Es para quien ya abrió el expediente.
    pub fn borrador(&self, expediente: &str, seccion: Seccion) -> Resultado<Option<Contenido>> {
        self.apartado(expediente, seccion.nombre())
    }

    /// Quita lo apartado: ya es una versión, o no se quiso guardar.
    pub fn quitar_borrador(&self, expediente: &str, seccion: Seccion) -> Resultado<()> {
        self.soltar(expediente, seccion.nombre())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cie::Catalogo;
    use crate::pruebas::{
        CLAVE, NOTA, abre, codigo, crear, escribir_nota, llena, nota_de, paciente, texto_de,
    };

    fn texto(texto: &str) -> Contenido {
        Contenido { texto: texto.into(), ..Contenido::default() }
    }

    #[test]
    fn un_expediente_individual_por_paciente_y_los_de_familia_que_hagan_falta() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let [uno, dos, tres] = [(); 3].map(|()| b.guardar_paciente(&paciente()).unwrap().uid);
        assert!(b.ver_paciente(&uno).unwrap().is_empty());
        // Uno de familia no cuenta como individual, ni antes ni después.
        let familia = b.nuevo_expediente(&[&uno, &dos, &tres]).unwrap();
        let individual = b.nuevo_expediente(&[&uno, &uno]).unwrap();
        assert_eq!(codigo(b.nuevo_expediente(&[&uno])), "expediente_repetido");
        let pareja = b.nuevo_expediente(&[&uno, &dos]).unwrap();
        b.nuevo_expediente(&[&uno, &dos]).unwrap();
        assert_eq!(codigo(b.nuevo_expediente(&[])), "no_esta");
        assert_eq!(codigo(b.nuevo_expediente(&[&uno, "nadie"])), "no_esta");

        let del_uno = b.ver_paciente(&uno).unwrap();
        assert_eq!(del_uno.len(), 4);
        let de = |uid: &str| del_uno.iter().find(|e| e.uid == uid).unwrap();
        assert_eq!((de(&familia).pacientes.len(), de(&pareja).pacientes.len()), (3, 2));
        assert_eq!((de(&individual).pacientes.as_slice(), de(&individual).notas), ([uno].as_slice(), 0));
        assert!(de(&individual).creado > 0);
        assert_eq!((b.ver_paciente(&dos).unwrap().len(), b.ver_paciente(&tres).unwrap().len()), (3, 1));
        // Cada uno con su nota.
        escribir_nota(&b, &familia, "de los tres").unwrap();
        escribir_nota(&b, &pareja, NOTA).unwrap();
        assert_eq!(
            (texto_de(&b, &familia).as_str(), texto_de(&b, &individual).as_str()),
            ("de los tres", "")
        );
    }

    #[test]
    fn guardar_agrega_una_version_y_las_anteriores_se_consultan() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        assert!(b.ver_expediente(&e).unwrap().1.is_empty());
        for s in Seccion::TODAS {
            assert_eq!(b.guardar_seccion(&e, s, &texto("primera")).unwrap().numero, 1);
        }
        let segunda = b.guardar_seccion(&e, Seccion::Historia, &texto("segunda")).unwrap();
        let igual = b.guardar_seccion(&e, Seccion::Historia, &texto("segunda")).unwrap();
        assert_eq!((segunda.numero, &igual), (2, &segunda), "sin cambios no hay versión nueva");
        let ultimo = b.eventos(&Default::default(), 1).unwrap().remove(0);
        assert_eq!((ultimo.accion.as_str(), ultimo.objeto.as_str()), ("expedientes.seccion", &*e));
        assert_eq!(ultimo.datos, r#"{"seccion":0,"version":2}"#);

        drop(b);
        let b = abre(dir.path(), CLAVE).unwrap();
        let (_, secciones) = b.ver_expediente(&e).unwrap();
        assert_eq!((secciones.len(), &secciones[&Seccion::Historia]), (5, &segunda));
        assert_eq!(secciones[&Seccion::Contactos].contenido, texto("primera"));
        let versiones = b.versiones(&e, Seccion::Historia).unwrap();
        assert_eq!((versiones.len(), versiones[0]), (2, (2, segunda.fecha)));
        assert_eq!(b.version(&e, Seccion::Historia, 1).unwrap().contenido, texto("primera"));
        assert_eq!(b.eventos(&Default::default(), 1).unwrap()[0].accion, "expedientes.historial");
        assert_eq!(codigo(b.version(&e, Seccion::Historia, 3)), "no_esta");
        assert_eq!(nota_de(&b, &p.uid), NOTA);
    }

    #[test]
    fn lo_que_se_lleva_escrito_se_aparta_sin_crear_versiones() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let s = Seccion::Medicacion;
        assert_eq!(b.borrador(&e, s).unwrap(), None);
        for t in ["Sertra", "Sertralina"] {
            b.guardar_borrador(&e, s, &texto(t)).unwrap();
        }
        assert_eq!(b.borrador(&e, s).unwrap(), Some(texto("Sertralina")));
        assert_eq!(b.borrador(&e, Seccion::Historia).unwrap(), None);
        assert!(b.versiones(&e, s).unwrap().is_empty() && b.ver_expediente(&e).unwrap().1.is_empty());
        // Al guardar la versión ya no hace falta, aunque diga lo mismo que la de antes.
        for _ in 0..2 {
            b.guardar_borrador(&e, s, &texto("Sertralina 50 mg")).unwrap();
            b.guardar_seccion(&e, s, &texto("Sertralina 50 mg")).unwrap();
            assert_eq!((b.borrador(&e, s).unwrap(), b.versiones(&e, s).unwrap().len()), (None, 1));
        }
        b.guardar_borrador(&e, s, &texto("no")).unwrap();
        b.quitar_borrador(&e, s).unwrap();
        assert_eq!(b.borrador(&e, s).unwrap(), None);
    }

    #[test]
    fn un_diagnostico_se_guarda_con_clave_titulo_y_uri() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let diagnosticos: Vec<_> = Catalogo::cie11().buscar("6B00", 1).into_iter().cloned().collect();
        let contenido = Contenido { texto: "Por confirmar".into(), diagnosticos };
        b.guardar_seccion(&e, Seccion::Diagnosticos, &contenido).unwrap();
        // Lo que hay en el sobre es lo que escribe Monali, con su contexto.
        let sobre: Vec<u8> = b.con.query_row("SELECT sobre FROM seccion", [], |f| f.get(0)).unwrap();
        let parte = Parte::Seccion { nombre: "diagnosticos", version: 1 };
        let json: serde_json::Value = b.llave_de(&e).unwrap().1.abrir_json(parte, &sobre).unwrap();
        let esperado = json!({ "texto": "Por confirmar", "diagnosticos": [{
            "codigo": "6B00", "descripcion": "Trastorno de ansiedad generalizada", "version": "cie11",
            "uri": "http://id.who.int/icd/release/11/mms/1712535455",
        }]});
        assert_eq!(json, esperado);
        assert_eq!(b.ver_expediente(&e).unwrap().1[&Seccion::Diagnosticos].contenido, contenido);
    }

    #[test]
    fn una_version_guardada_no_se_cambia_ni_se_borra_con_sql() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        for t in ["primera", "segunda"] {
            b.guardar_seccion(&e, Seccion::Historia, &texto(t)).unwrap();
        }
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        for sql in [
            "UPDATE seccion SET fecha = 0",
            "UPDATE OR REPLACE seccion SET version = 1 WHERE version = 2",
            "DELETE FROM seccion WHERE version = 1",
            "DELETE FROM seccion",
            "INSERT OR REPLACE INTO seccion SELECT expediente, nombre, version, 0, x'00' FROM seccion",
            "REPLACE INTO seccion SELECT expediente, nombre, 1, 0, x'00' FROM seccion WHERE version = 2",
            "INSERT INTO seccion SELECT expediente, nombre, 9, 0, x'00' FROM seccion WHERE version = 2",
        ] {
            let error = b.con.execute(sql, []).unwrap_err().to_string();
            assert!(error.contains("solo insercion"), "{sql}: {error}");
        }
        assert!(b.con.prepare("SELECT rowid FROM seccion").is_err(), "sin otra forma de reemplazar una fila");
        assert_eq!(b.version(&e, Seccion::Historia, 1).unwrap().contenido, texto("primera"));
    }

    #[test]
    fn una_version_movida_a_otro_lugar_no_abre() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        b.guardar_seccion(&e, Seccion::Historia, &texto("primera")).unwrap();
        b.con
            .execute("INSERT INTO seccion SELECT expediente, 'medicacion', 1, fecha, sobre FROM seccion", [])
            .unwrap();
        assert_eq!(codigo(b.ver_expediente(&e)), "autenticacion");
    }
}
