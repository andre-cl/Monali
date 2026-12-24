//! Las plantillas de nota que hay en la bóveda: las incluidas y las propias, cada una con sus versiones. Las
//! reglas son las de `backend/apps/templates_engine`. La base no deja tocar una versión ya guardada.

use rusqlite::{Connection, OptionalExtension, params};
use zeroize::Zeroizing;

use crate::base::{Boveda, LLAVE, ahora};
use crate::bitacora::Accion;
use crate::llaves;
use crate::plantilla::{Plantilla, es_identificador};
use crate::sodio::Llave;
use crate::{Error, Resultado, sobre};

/// En orden de clave, como las muestra Monali. La primera es la que se usa si no se elige otra.
const INCLUIDAS: [&str; 5] = [
    include_str!("../../../content/templates/birp.yaml"),
    include_str!("../../../content/templates/dap.yaml"),
    include_str!("../../../content/templates/narrativa.yaml"),
    include_str!("../../../content/templates/primera_vez.yaml"),
    include_str!("../../../content/templates/soap.yaml"),
];

/// Una versión de una plantilla.
#[derive(Clone)]
pub struct Version {
    /// El de la plantilla: el mismo en todas sus versiones.
    pub uid: String,
    pub numero: u32,
    pub propia: bool,
    pub archivada: bool,
    pub plantilla: Plantilla,
}

fn contexto(uid: &str, version: u32) -> String {
    format!("lite:plantilla:{uid}:{version}")
}

fn agregar(con: &Connection, llave: &Llave, uid: &str, version: u32, fuente: &str) -> Resultado<()> {
    let sobre = sobre::cifrar(llave, LLAVE, fuente.as_bytes(), &contexto(uid, version));
    con.execute("INSERT INTO version_plantilla VALUES (?, ?, ?, ?)", params![uid, version, ahora(), sobre])?;
    Ok(())
}

/// Número y texto de la versión más nueva.
fn ultima(con: &Connection, llave: &Llave, uid: &str) -> Resultado<(u32, Zeroizing<Vec<u8>>)> {
    let consulta =
        "SELECT version, sobre FROM version_plantilla WHERE plantilla = ? ORDER BY version DESC LIMIT 1";
    let (version, sobre): (_, Vec<u8>) = con.query_row(consulta, [uid], |f| Ok((f.get(0)?, f.get(1)?)))?;
    Ok((version, sobre::abrir(llave, &sobre, &contexto(uid, version)).map(Zeroizing::new)?))
}

/// Pone las incluidas que falten y agrega una versión a las que cambiaron con el programa. Dice cuántas.
pub(crate) fn sembrar(con: &Connection, llave: &Llave) -> Resultado<i64> {
    sembrar_estas(con, llave, INCLUIDAS)
}

fn sembrar_estas(con: &Connection, llave: &Llave, fuentes: [&str; 5]) -> Resultado<i64> {
    let mut nuevas = 0;
    for fuente in fuentes {
        // Se guardan y comparan bytes, y Git puede haberlos bajado con finales de línea de Windows.
        let fuente = &fuente.replace("\r\n", "\n");
        let clave = Plantilla::de_fuente(fuente)?.clave;
        let consulta = "SELECT uid FROM plantilla WHERE incluida = ?";
        let uid: Option<String> = con.query_row(consulta, [&clave], |f| f.get(0)).optional()?;
        let (uid, version) = match uid {
            Some(uid) => {
                let (version, guardada) = ultima(con, llave, &uid)?;
                if guardada.as_slice() == fuente.as_bytes() {
                    continue;
                }
                (uid, version + 1)
            }
            None => {
                let uid = llaves::uid();
                con.execute("INSERT INTO plantilla VALUES (?, ?, NULL)", [&uid, &clave])?;
                (uid, 1)
            }
        };
        agregar(con, llave, &uid, version, fuente)?;
        nuevas += 1;
    }
    Ok(nuevas)
}

/// Una clave válida a partir del nombre: «Sesión de pareja» da `sesion_de_pareja`.
fn clave_de(nombre: &str) -> String {
    let letra = |c: char| if c.is_ascii_alphanumeric() { c } else { '_' };
    let clave: String = crate::base::simple(nombre).chars().map(letra).take(36).collect();
    let clave = clave.trim_matches(|c: char| !c.is_ascii_lowercase()).to_owned();
    if es_identificador(&clave) { clave } else { "plantilla".into() }
}

impl Boveda {
    /// La versión más nueva de cada una: primero las incluidas y luego las propias, por nombre.
    pub fn plantillas(&self) -> Resultado<Vec<Version>> {
        let mut consulta = self.con.prepare(
            "SELECT plantilla, MAX(version) FROM version_plantilla v JOIN plantilla p ON p.uid = v.plantilla
             GROUP BY plantilla ORDER BY p.incluida IS NULL, p.incluida",
        )?;
        let filas = consulta.query_map([], |f| Ok((f.get::<_, String>(0)?, f.get(1)?)))?;
        let mut todas: Vec<_> = filas
            .map(|f| f.map_err(Error::from).and_then(|(uid, v)| self.plantilla(&uid, v)))
            .collect::<Result<_, _>>()?;
        // Estable: las incluidas, que ya vienen en orden, se quedan donde están.
        todas.sort_by_cached_key(|v| {
            v.propia.then(|| crate::base::simple(crate::plantilla::en_idioma(&v.plantilla.nombre, "es")))
        });
        Ok(todas)
    }

    pub fn plantilla(&self, uid: &str, numero: u32) -> Resultado<Version> {
        let fila = self.con.query_row(
            "SELECT p.incluida IS NULL, p.archivada IS NOT NULL, v.sobre
             FROM version_plantilla v JOIN plantilla p ON p.uid = v.plantilla WHERE p.uid = ? AND v.version = ?",
            params![uid, numero],
            |f| Ok((f.get(0)?, f.get(1)?, f.get::<_, Vec<u8>>(2)?)),
        );
        let (propia, archivada, sobre) = fila.optional()?.ok_or(Error::NoEsta)?;
        let fuente = sobre::abrir(&self.llave, &sobre, &contexto(uid, numero))?;
        let fuente = std::str::from_utf8(&fuente).map_err(|_| Error::Cripto("formato"))?;
        let plantilla = Plantilla::de_fuente(fuente)?;
        Ok(Version { uid: uid.into(), numero, propia, archivada, plantilla })
    }

    /// Una nueva (sin `uid`), o una versión nueva de una propia. La clave la pone el programa: no se repite ni
    /// cambia. Si dice lo mismo que la última no guarda nada, y devuelve esa.
    pub fn guardar_plantilla(&self, uid: Option<&str>, mut nueva: Plantilla) -> Resultado<Version> {
        self.juntos(|| {
            let (uid, version, accion) = match uid {
                Some(uid) => {
                    let consulta = "SELECT MAX(version) FROM version_plantilla WHERE plantilla = ?";
                    let numero: Option<u32> = self.con.query_row(consulta, [uid], |f| f.get(0))?;
                    let actual = self.plantilla(uid, numero.unwrap_or(0))?;
                    if !actual.propia {
                        return Err(Error::Dato("plantilla_incluida"));
                    }
                    nueva.clave.clone_from(&actual.plantilla.clave);
                    if nueva.a_fuente()? == actual.plantilla.a_fuente()? {
                        return Ok(actual);
                    }
                    (uid.to_owned(), actual.numero + 1, Accion::PlantillaVersion)
                }
                None => {
                    let usadas: Vec<_> = self.plantillas()?.into_iter().map(|v| v.plantilla.clave).collect();
                    let base = clave_de(crate::plantilla::en_idioma(&nueva.nombre, "es"));
                    let otras = (2..).map(|n| format!("{base}_{n}"));
                    let libre = std::iter::once(base.clone()).chain(otras).find(|c| !usadas.contains(c));
                    nueva.clave = libre.unwrap_or_default();
                    let uid = llaves::uid();
                    self.con.execute("INSERT INTO plantilla VALUES (?, NULL, NULL)", [&uid])?;
                    (uid, 1, Accion::PlantillaAlta)
                }
            };
            let fuente = Zeroizing::new(nueva.a_fuente()?);
            Plantilla::de_fuente(&fuente)?;
            agregar(&self.con, &self.llave, &uid, version, &fuente)?;
            self.registrar(accion, &uid, &[("version", version.into())])?;
            self.plantilla(&uid, version)
        })
    }

    /// Deja de ofrecerse para notas nuevas, o vuelve. Las notas que la usan no cambian.
    pub fn archivar_plantilla(&self, uid: &str, archivar: bool) -> Resultado<()> {
        self.juntos(|| {
            let fecha = archivar.then(ahora);
            let consulta = "UPDATE plantilla SET archivada = ? WHERE uid = ? AND incluida IS NULL";
            if self.con.execute(consulta, params![fecha, uid])? == 0 {
                return Err(Error::Dato("plantilla_incluida"));
            }
            self.registrar(Accion::PlantillaArchivar, uid, &[("archivada", archivar.into())])
        })
    }

    /// Con cuál empieza una nota nueva: la que se eligió, si sigue activa, o la primera incluida.
    pub fn plantilla_por_defecto(&self) -> Resultado<Version> {
        let elegida = self.ajustes()?.plantilla;
        let mut activas: Vec<_> = self.plantillas()?.into_iter().filter(|v| !v.archivada).collect();
        let i = activas.iter().position(|v| v.uid == elegida).unwrap_or(0);
        if i < activas.len() { Ok(activas.swap_remove(i)) } else { Err(Error::NoEsta) }
    }

    pub fn usar_por_defecto(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            let ajustes = crate::perfil::Ajustes { plantilla: uid.into(), ..self.ajustes()? };
            self.guardar(crate::base::AJUSTES, &ajustes)?;
            self.registrar(Accion::PlantillaPredeterminada, uid, &[])
        })
    }
}

#[cfg(test)]
mod tests {
    use serde_json::{Value, json};

    use super::*;
    use crate::notas::{Borrador, Firma};
    use crate::pruebas::{CLAVE, abre, codigo, crear, en_narrativa, llena, propia};

    #[test]
    fn las_incluidas_vienen_puestas_y_no_se_editan() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let todas = b.plantillas().unwrap();
        let claves: Vec<_> = todas.iter().map(|v| (v.plantilla.clave.as_str(), v.numero, v.propia)).collect();
        assert_eq!(claves, ["birp", "dap", "narrativa", "primera_vez", "soap"].map(|c| (c, 1, false)));
        let carpeta = concat!(env!("CARGO_MANIFEST_DIR"), "/../../content/templates");
        assert_eq!(
            std::fs::read_dir(carpeta).unwrap().count(),
            INCLUIDAS.len(),
            "falta agregar una a INCLUIDAS"
        );
        let incluida = &todas[0];
        assert_eq!(codigo(b.guardar_plantilla(Some(&incluida.uid), propia())), "plantilla_incluida");
        assert_eq!(codigo(b.archivar_plantilla(&incluida.uid, true)), "plantilla_incluida");
        assert_eq!(codigo(b.guardar_plantilla(Some("nadie"), propia())), "no_esta");
        assert_eq!(b.plantilla_por_defecto().unwrap().uid, incluida.uid);
        drop(b);
        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(b.plantillas().unwrap().len(), 5, "no se repiten");
        assert_eq!(b.eventos(&Default::default(), 1).unwrap()[0].accion, "auth.login");
    }

    /// Git puede bajar `content/` con finales de línea de Windows. Una base que va y viene entre sistemas no debe
    /// ganar versiones por eso.
    #[test]
    fn los_finales_de_linea_no_dan_una_version_nueva() {
        let dir = tempfile::tempdir().unwrap();
        let (b, _) = llena(dir.path());
        let con_crlf = INCLUIDAS.map(|f| f.replace("\r\n", "\n").replace('\n', "\r\n"));
        let con_lf = INCLUIDAS.map(|f| f.replace("\r\n", "\n"));
        let sembrar = |fuentes: &[String; 5]| {
            sembrar_estas(&b.con, &b.llave, fuentes.each_ref().map(String::as_str)).unwrap()
        };
        let guardadas = || {
            b.plantillas()
                .unwrap()
                .iter()
                .map(|v| ultima(&b.con, &b.llave, &v.uid).unwrap())
                .collect::<Vec<_>>()
        };
        let antes = guardadas();
        assert_eq!((sembrar(&con_crlf), sembrar(&con_lf)), (0, 0));
        assert_eq!(guardadas(), antes);
        // Una base que nace en Windows guarda lo mismo.
        b.con
            .execute_batch(
                "DROP TRIGGER version_plantilla_no_delete; DROP TRIGGER plantilla_no_delete;
                 PRAGMA foreign_keys=OFF; DELETE FROM version_plantilla; DELETE FROM plantilla",
            )
            .unwrap();
        assert_eq!((sembrar(&con_crlf), sembrar(&con_lf)), (5, 0));
        assert_eq!(guardadas(), antes);
    }

    #[test]
    fn una_incluida_que_cambia_con_el_programa_da_una_version_nueva() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        // Como la habría dejado un programa anterior, con otra narrativa.
        let vieja = INCLUIDAS[2].replace("Riesgo suicida", "Riesgo de antes");
        let campos = json!({ "nota": "x", "riesgo_suicida": true });
        let uid = en_narrativa(&b, &e, &campos).plantilla.to_owned();
        b.con.execute_batch("DROP TRIGGER version_plantilla_no_update").unwrap();
        let sobre = sobre::cifrar(&b.llave, LLAVE, vieja.as_bytes(), &contexto(&uid, 1));
        b.con
            .execute("UPDATE version_plantilla SET sobre = ? WHERE plantilla = ?", params![sobre, uid])
            .unwrap();
        let nota = b.firmar_nota(&en_narrativa(&b, &e, &campos)).unwrap();
        drop(b);

        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(b.eventos(&Default::default(), 1).unwrap()[0].datos, r#"{"nuevas":1}"#);
        let nueva = b.plantillas().unwrap().remove(2);
        assert_eq!((nueva.numero, &nueva.uid), (2, &uid));
        let nota = b.notas(&e).unwrap().into_iter().find(|n| n.uid == nota).unwrap();
        let suya = b.plantilla(&nota.plantilla, nota.version).unwrap().plantilla;
        assert_eq!((nota.version, &suya.campos[1].etiqueta["es"]), (1, &json!("Riesgo de antes")));
    }

    #[test]
    fn cambiar_una_plantilla_no_altera_las_notas_de_la_version_anterior() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let primera = b.guardar_plantilla(None, propia()).unwrap();
        assert_eq!(
            (primera.numero, primera.propia, &*primera.plantilla.clave),
            (1, true, "bitacora_onirica")
        );
        let igual = b.guardar_plantilla(Some(&primera.uid), propia()).unwrap();
        assert_eq!(igual.numero, 1, "sin cambios no hay versión nueva");
        let campos = json!({ "relato": "Un faro", "animo": 9, "clima": "crisis" });
        let nota = |version| Borrador {
            uid: None,
            expediente: &e,
            plantilla: &primera.uid,
            version,
            campos: campos.as_object().unwrap(),
        };
        let (firmada, borrador) = (b.firmar_nota(&nota(1)).unwrap(), b.guardar_nota(&nota(1)).unwrap());
        let ver = |b: &Boveda| {
            let notas = b.notas(&e).unwrap();
            [&firmada, &borrador].map(|uid| {
                let n = notas.iter().find(|n| n.uid == *uid).unwrap().clone();
                let suya = b.plantilla(&n.plantilla, n.version).unwrap().plantilla.a_fuente().unwrap();
                (n, suya)
            })
        };
        let antes = ver(&b);
        assert_eq!(antes[0].0.contenido.as_ref().unwrap().alertas, ["clima"]);

        // Otra versión: sin ese campo, y con otra alerta y otro nombre.
        let mut otra = propia();
        otra.campos.retain(|c| c.id != "clima");
        otra.campos[2].alerta = serde_json::from_value(json!({ "al_menos": 9 })).unwrap();
        otra.nombre = "Sueños".into();
        let segunda = b.guardar_plantilla(Some(&primera.uid), otra).unwrap();
        assert_eq!(
            (segunda.numero, &*segunda.plantilla.clave),
            (2, "bitacora_onirica"),
            "la clave no cambia"
        );
        assert!(ver(&b) == antes);
        assert_eq!(antes[0].0.firmada.unwrap().1, Firma::Verifica);
        assert_eq!(codigo(b.guardar_nota(&nota(2))), "nota_campo", "en la nueva ya no existe ese campo");
        // El borrador se sigue escribiendo con la suya.
        b.guardar_nota(&Borrador { uid: Some(&borrador), ..nota(1) }).unwrap();

        // Archivarla la quita de las que se ofrecen, no de las notas.
        b.usar_por_defecto(&primera.uid).unwrap();
        assert_eq!(b.plantilla_por_defecto().unwrap().numero, 2);
        b.archivar_plantilla(&primera.uid, true).unwrap();
        assert!(b.plantillas().unwrap().last().unwrap().archivada);
        assert_eq!(b.plantilla_por_defecto().unwrap().plantilla.clave, "birp");
        assert!(ver(&b)[0] == antes[0]);

        // Ni con SQL directo.
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        for sql in [
            "UPDATE version_plantilla SET sobre = x'00'",
            "UPDATE OR REPLACE version_plantilla SET version = 1 WHERE version = 2",
            "UPDATE version_plantilla SET plantilla = 'x'",
            "DELETE FROM version_plantilla",
            "DELETE FROM version_plantilla WHERE version = 1",
            "INSERT OR REPLACE INTO version_plantilla SELECT plantilla, version, 0, x'00' FROM version_plantilla",
            "REPLACE INTO version_plantilla SELECT plantilla, 1, 0, x'00' FROM version_plantilla WHERE version = 2",
            "INSERT INTO version_plantilla SELECT plantilla, 9, 0, x'00' FROM version_plantilla",
            "DELETE FROM plantilla",
            "UPDATE plantilla SET uid = 'x' WHERE incluida IS NULL",
            "UPDATE OR REPLACE plantilla SET incluida = 'soap' WHERE incluida IS NULL",
            "INSERT OR REPLACE INTO plantilla SELECT uid, incluida, NULL FROM plantilla",
            "INSERT OR REPLACE INTO plantilla VALUES ('x', 'soap', NULL)",
        ] {
            let error = b.con.execute(sql, []).err().and_then(|e| e.sqlite_extended_error_code());
            assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
        }
        assert!(ver(&b)[0] == antes[0]);
    }

    #[test]
    fn cada_plantilla_propia_tiene_su_clave() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let clave = |nombre: &str| {
            let nueva = Plantilla { nombre: nombre.into(), ..propia() };
            b.guardar_plantilla(None, nueva).unwrap().plantilla.clave
        };
        assert_eq!(
            ["SOAP", "SOAP", "2.ª sesión", "日本"].map(clave),
            ["soap_2", "soap_3", "_sesion", "plantilla"].map(|c| c.trim_start_matches('_'))
        );
        assert!(clave(&"larga ".repeat(20)).len() <= 40);
        let vacia = Plantilla { nombre: Value::from(""), ..propia() };
        assert_eq!(codigo(b.guardar_plantilla(None, vacia)), "plantilla_texto");
        assert_eq!(b.plantillas().unwrap().len(), 10, "la que falló no deja nada");
    }
}
