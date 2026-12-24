//! Las notas de un expediente: borrador, firma y anexos. Las reglas son las de `backend/apps/records/notes.py`.
//! Una nota firmada no cambia nunca: la base no deja tocarla (`esquema/v2.sql`) y, si alguien le da la vuelta,
//! su firma deja de verificar.

use rusqlite::{OptionalExtension, Transaction, params};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

use crate::adjuntos::Adjunto;
use crate::base::{Boveda, ahora, llave};
use crate::bitacora::Accion;
use crate::expediente::{LlaveExpediente, Parte};
use crate::identidad::{self, NotaFirmada};
use crate::llaves::{self, Uid};
use crate::secciones::contexto_llave;
use crate::sodio::{self, Llave};
use crate::{Error, Resultado, sobre};

/// Lo que va dentro del sobre, igual que en Monali. `alertas` son ids de campos de la plantilla.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Contenido {
    pub campos: Map<String, Value>,
    pub alertas: Vec<String>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Firma {
    /// La firmó la llave de esta cuenta, y es exactamente lo que se firmó, en su lugar.
    Verifica,
    /// La nota, su lugar, la firma o la llave que la firmó no son los de cuando se firmó.
    NoVerifica,
    /// No hay con qué comprobarla, o la firma está bien pero la nota no abre. No quiere decir que alguien la
    /// haya cambiado.
    SinComprobar,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Anexo {
    pub uid: String,
    /// Milisegundos UTC.
    pub fecha: i64,
    /// `None` si no abre.
    pub texto: Option<String>,
    pub adjuntos: Vec<Adjunto>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Nota {
    pub uid: String,
    /// La plantilla y la versión con que se escribió.
    pub plantilla: String,
    pub version: u32,
    pub rev: u32,
    pub creada: i64,
    pub actualizada: i64,
    /// Cuándo se firmó, y si la firma sigue siendo buena. `None`: es un borrador.
    pub firmada: Option<(i64, Firma)>,
    /// El hash de lo que se firmó, en hexadecimal.
    pub sha256: Option<String>,
    pub con_alerta: bool,
    /// `None` si no abre: una nota dañada no esconde a las demás.
    pub contenido: Option<Contenido>,
    pub anexos: Vec<Anexo>,
    /// Los de la nota, que su firma cubre.
    pub adjuntos: Vec<Adjunto>,
    /// Los del anexo que se está escribiendo.
    pub por_anexar: Vec<Adjunto>,
}

/// Lo que se está escribiendo.
#[derive(Clone, Copy)]
pub struct Borrador<'a> {
    /// `None`: todavía no se guarda ni una vez.
    pub uid: Option<&'a str>,
    pub expediente: &'a str,
    pub plantilla: &'a str,
    pub version: u32,
    pub campos: &'a Map<String, Value>,
}

/// El uid y la firma de cada adjunto. `None`: no es una firma.
pub(crate) type Firmas = Vec<(Uid, Option<identidad::Firma>)>;

/// Los sobres y las firmas de una nota, como están en la base.
struct Guardada {
    adjuntos: Firmas,
    sobre: Vec<u8>,
    sha256: Option<Vec<u8>>,
    firma: Option<Vec<u8>>,
    publica: Option<Vec<u8>>,
}

impl Guardada {
    /// `mia`: la pública de firma de la cuenta. `abre`: la nota abrió con su contexto, que la ata a su lugar.
    fn comprobar(&self, expediente: &Uid, nota: &Uid, rev: u32, mia: Option<&Llave>, abre: bool) -> Firma {
        let (Some(sha256), Some(firma), Some(publica), Some(mia)) =
            (&self.sha256, &self.firma, &self.publica, mia)
        else {
            return Firma::SinComprobar;
        };
        let adjuntos = &prestadas(&self.adjuntos);
        let firmada = NotaFirmada { expediente, nota, rev, sobre: &self.sobre, adjuntos };
        let buena = publica == mia
            && *sha256 == sodio::sha256(&self.sobre)
            && firma.as_slice().try_into().is_ok_and(|firma| firmada.verifica(mia, firma));
        match (buena, abre) {
            (false, _) => Firma::NoVerifica,
            (true, true) => Firma::Verifica,
            (true, false) => Firma::SinComprobar,
        }
    }
}

fn prestadas(firmas: &Firmas) -> Vec<(&Uid, Option<&identidad::Firma>)> {
    firmas.iter().map(|(uid, firma)| (uid, firma.as_ref())).collect()
}

pub(crate) fn leer_uid(uid: &str) -> Resultado<Uid> {
    Uid::leer(uid).ok_or(Error::Cripto("formato"))
}

impl Boveda {
    /// Todas las notas de un expediente, de la más vieja a la más nueva. Queda en la bitácora.
    pub fn notas(&self, expediente: &str) -> Resultado<Vec<Nota>> {
        self.juntos(|| {
            let (exp, llave) = self.llave_de(expediente)?;
            let mia = self.identidad().ok().map(|yo| yo.publica_firma);
            let mut consulta = self.con.prepare(
                "SELECT uid, plantilla, version_plantilla, rev, creada, actualizada, firmada, con_alerta,
                 sobre, sha256, firma, publica FROM nota WHERE expediente = ? ORDER BY creada, uid",
            )?;
            let filas = consulta.query_map([expediente], |f| {
                let nota = Nota {
                    uid: f.get(0)?,
                    plantilla: f.get(1)?,
                    version: f.get(2)?,
                    rev: f.get(3)?,
                    creada: f.get(4)?,
                    actualizada: f.get(5)?,
                    firmada: f.get::<_, Option<i64>>(6)?.map(|fecha| (fecha, Firma::SinComprobar)),
                    sha256: f.get::<_, Option<Vec<u8>>>(9)?.map(|h| llaves::hex(&h)),
                    con_alerta: f.get(7)?,
                    contenido: None,
                    anexos: vec![],
                    adjuntos: vec![],
                    por_anexar: vec![],
                };
                let (adjuntos, sobre) = (vec![], f.get(8)?);
                let (sha256, firma, publica) = (f.get(9)?, f.get(10)?, f.get(11)?);
                Ok((nota, Guardada { adjuntos, sobre, sha256, firma, publica }))
            })?;
            let mut notas = vec![];
            for fila in filas {
                let (mut nota, mut guardada) = fila?;
                let uid = leer_uid(&nota.uid)?;
                (nota.adjuntos, nota.por_anexar) =
                    self.adjuntos_de(&llave, "nota", &nota.uid)?.into_iter().partition(|a| a.anexo.is_none());
                guardada.adjuntos = self.firmas_de_adjuntos(&nota.uid)?;
                nota.contenido =
                    llave.abrir_json(Parte::Nota { uid: &uid, rev: nota.rev }, &guardada.sobre).ok();
                if let Some((_, firma)) = &mut nota.firmada {
                    *firma = guardada.comprobar(&exp, &uid, nota.rev, mia.as_ref(), nota.contenido.is_some());
                    nota.anexos = self.anexos(&llave, &uid)?;
                    for anexo in &mut nota.anexos {
                        let es_suyo = |a: &mut Adjunto| a.anexo.as_ref() == Some(&anexo.uid);
                        anexo.adjuntos = nota.por_anexar.extract_if(.., es_suyo).collect();
                    }
                }
                notas.push(nota);
            }
            self.registrar(Accion::NotaListar, expediente, &[("resultados", notas.len() as i64)])?;
            Ok(notas)
        })
    }

    fn anexos(&self, llave: &LlaveExpediente, nota: &Uid) -> Resultado<Vec<Anexo>> {
        let mut consulta =
            self.con.prepare("SELECT uid, fecha, sobre FROM anexo WHERE nota = ? ORDER BY fecha, uid")?;
        let filas = consulta.query_map([nota.to_string()], |f| {
            Ok((f.get::<_, String>(0)?, f.get(1)?, f.get::<_, Vec<u8>>(2)?))
        })?;
        filas
            .map(|fila| {
                let (uid, fecha, sobre) = fila?;
                let claro = llave.abrir(Parte::Anexo { nota, uid: &leer_uid(&uid)? }, &sobre).ok();
                let texto = claro.and_then(|c| String::from_utf8(c.to_vec()).ok());
                Ok(Anexo { uid, fecha, texto, adjuntos: vec![] })
            })
            .collect()
    }

    /// El expediente de una nota que se puede ver, su `rev`, y si ya está firmada.
    pub(crate) fn lugar(&self, nota: &str) -> Resultado<(String, u32, bool)> {
        let consulta = "SELECT n.expediente, n.rev, n.firmada IS NOT NULL
                        FROM nota n JOIN expediente_visible e ON e.uid = n.expediente WHERE n.uid = ?";
        let fila = self.con.query_row(consulta, [nota], |f| Ok((f.get(0)?, f.get(1)?, f.get(2)?)));
        fila.optional()?.ok_or(Error::NoEsta)
    }

    pub(crate) fn borrador_de(&self, nota: &str) -> Resultado<(String, u32)> {
        match self.lugar(nota)? {
            (_, _, true) => Err(Error::Dato("nota_firmada")),
            (expediente, rev, false) => Ok((expediente, rev)),
        }
    }

    /// Crea un borrador o lo reescribe, y devuelve su uid. Pueden faltar campos, pero lo que traiga debe ser
    /// válido.
    pub fn guardar_nota(&self, b: &Borrador<'_>) -> Resultado<String> {
        self.guardar_revisada(b, false)
    }

    fn guardar_revisada(&self, b: &Borrador<'_>, completa: bool) -> Resultado<String> {
        self.juntos(|| {
            let llave = self.llave_de(b.expediente)?.1;
            let plantilla = self.plantilla(b.plantilla, b.version)?.plantilla;
            let alertas = plantilla.revisar(b.campos, completa).map_err(|id| Error::Campo(id.into()))?;
            let (uid, rev) = match b.uid {
                Some(uid) => {
                    let (expediente, rev) = self.borrador_de(uid)?;
                    if expediente != b.expediente {
                        return Err(Error::NoEsta);
                    }
                    (leer_uid(uid)?, rev + 1)
                }
                None => (Uid::nuevo(), 1),
            };
            let datos = json!({ "campos": b.campos, "alertas": alertas });
            let sobre = llave.cifrar_json(Parte::Nota { uid: &uid, rev }, &datos)?;
            let (uid, con_alerta, fecha) = (uid.to_string(), !alertas.is_empty(), ahora());
            if b.uid.is_some() {
                self.con.execute(
                    "UPDATE nota SET plantilla = ?, version_plantilla = ?, rev = ?, sobre = ?, con_alerta = ?,
                     actualizada = ? WHERE uid = ?",
                    params![b.plantilla, b.version, rev, sobre, con_alerta, fecha, uid],
                )?;
            } else {
                self.con.execute(
                    "INSERT INTO nota VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?8, NULL, NULL, NULL, NULL)",
                    params![uid, b.expediente, b.plantilla, b.version, rev, sobre, con_alerta, fecha],
                )?;
            }
            self.registrar(Accion::NotaBorrador, &uid, &[("rev", rev.into())])?;
            Ok(uid)
        })
    }

    /// Guarda lo que está a la vista y lo firma, en un solo paso. Después no cambia nunca. Si falta un campo
    /// obligatorio no hace nada y dice cuál.
    pub fn firmar_nota(&self, b: &Borrador<'_>) -> Resultado<String> {
        self.juntos(|| {
            let nota = self.guardar_revisada(b, true)?;
            let (uid, expediente) = (leer_uid(&nota)?, leer_uid(b.expediente)?);
            let consulta = "SELECT rev, sobre FROM nota WHERE uid = ?";
            let (rev, sobre): (_, Vec<u8>) =
                self.con.query_row(consulta, [&nota], |f| Ok((f.get(0)?, f.get(1)?)))?;
            let yo = self.identidad()?;
            let firmas = self.firmas_de_adjuntos(&nota)?;
            let adjuntos = &prestadas(&firmas);
            let firmada = NotaFirmada { expediente: &expediente, nota: &uid, rev, sobre: &sobre, adjuntos };
            let firma = yo.firmar_nota(&firmada);
            self.con.execute(
                "UPDATE nota SET firmada = ?, sha256 = ?, firma = ?, publica = ? WHERE uid = ?",
                params![ahora(), sodio::sha256(&sobre), firma, yo.publica_firma, nota],
            )?;
            self.registrar(Accion::NotaFirmada, &nota, &[("rev", rev.into())])?;
            Ok(nota)
        })
    }

    /// Borra un borrador y sus adjuntos. No se puede recuperar.
    pub fn descartar_nota(&self, nota: &str) -> Resultado<()> {
        self.juntos(|| {
            self.borrador_de(nota)?;
            self.con.execute("DELETE FROM adjunto WHERE nota = ?", [nota])?;
            self.con.execute("DELETE FROM nota WHERE uid = ?", [nota])?;
            self.registrar(Accion::NotaDescartar, nota, &[])
        })
    }

    /// Le agrega a una nota firmada un texto con la fecha de hoy, y los adjuntos que se le pusieron. Tampoco se cambia ni se borra.
    pub fn anexar(&self, nota: &str, texto: &str) -> Resultado<()> {
        self.juntos(|| {
            let (expediente, _, firmada) = self.lugar(nota)?;
            if !firmada {
                return Err(Error::Dato("nota_sin_firmar"));
            }
            if texto.trim().is_empty() {
                return Err(Error::Dato("anexo_vacio"));
            }
            let (llave, uid) = (self.llave_de(&expediente)?.1, self.anexo_en_curso(nota)?);
            let sobre = llave.cifrar(Parte::Anexo { nota: &leer_uid(nota)?, uid: &uid }, texto.as_bytes());
            let uid = uid.to_string();
            self.con.execute("INSERT INTO anexo VALUES (?, ?, ?, ?)", params![uid, nota, ahora(), sobre])?;
            self.soltar(&expediente, &lugar_anexo(nota))?;
            self.registrar(Accion::NotaAnexo, nota, &[])
        })
    }

    /// El uid del anexo que se está escribiendo: el que ya llevan sus adjuntos, o uno nuevo.
    pub(crate) fn anexo_en_curso(&self, nota: &str) -> Resultado<Uid> {
        let consulta = "SELECT anexo FROM adjunto a WHERE nota = ? AND anexo IS NOT NULL
                        AND NOT EXISTS (SELECT 1 FROM anexo x WHERE x.uid = a.anexo) LIMIT 1";
        let uid = self.con.query_row(consulta, [nota], |f| f.get::<_, String>(0)).optional()?;
        uid.map_or_else(|| Ok(Uid::nuevo()), |uid| leer_uid(&uid))
    }

    /// Olvida el anexo que se está escribiendo, con sus adjuntos. No se puede recuperar.
    pub fn descartar_anexo(&self, nota: &str) -> Resultado<()> {
        self.juntos(|| {
            let expediente = self.lugar(nota)?.0;
            self.soltar(&expediente, &lugar_anexo(nota))?;
            let uid = self.anexo_en_curso(nota)?.to_string();
            self.con.execute("DELETE FROM adjunto WHERE nota = ? AND anexo = ?", [nota, &uid])?;
            self.registrar(Accion::ExpedienteBorrador, &expediente, &[("anexo", 0)])
        })
    }

    /// Aparta el anexo que se está escribiendo. Vacío, lo quita.
    pub fn guardar_borrador_anexo(&self, nota: &str, texto: &str) -> Resultado<()> {
        self.juntos(|| {
            let expediente = self.lugar(nota)?.0;
            if texto.trim().is_empty() {
                return self.soltar(&expediente, &lugar_anexo(nota));
            }
            self.apartar(&expediente, &lugar_anexo(nota), &texto)?;
            self.registrar(Accion::ExpedienteBorrador, &expediente, &[("anexo", 1)])
        })
    }

    /// El anexo que quedó a medias. Es para quien ya abrió la nota.
    pub fn borrador_anexo(&self, nota: &str) -> Resultado<Option<String>> {
        self.apartado(&self.lugar(nota)?.0, &lugar_anexo(nota))
    }
}

fn lugar_anexo(nota: &str) -> String {
    format!("anexo:{nota}")
}

/// Las notas de la versión 1 de la base eran un texto sin plantilla, una por expediente. Quedan como borradores
/// de la narrativa, con ese texto en su campo «Nota».
pub(crate) fn con_plantilla(tx: &Transaction<'_>, boveda: &Llave) -> Resultado<()> {
    let narrativa: String =
        tx.query_row("SELECT uid FROM plantilla WHERE incluida = 'narrativa'", [], |f| f.get(0))?;
    let mut consulta = tx.prepare(
        "SELECT n.uid, n.expediente, n.rev, n.sobre, l.version, l.sobre, MIN(e.momento), MAX(e.momento)
         FROM nota1 n JOIN llave_expediente l ON l.expediente = n.expediente
         LEFT JOIN evento e ON e.objeto = n.uid AND e.accion = 'notas.borrador' GROUP BY n.uid",
    )?;
    let mut filas = consulta.query([])?;
    while let Some(f) = filas.next()? {
        let (nota, expediente): (String, String) = (f.get(0)?, f.get(1)?);
        let (rev, version): (u32, u32) = (f.get(2)?, f.get(4)?);
        let (uid, exp) = (leer_uid(&nota)?, leer_uid(&expediente)?);
        let envuelta = sobre::abrir(boveda, &f.get::<_, Vec<u8>>(5)?, &contexto_llave(&exp, version))?;
        let llave = LlaveExpediente::de(exp, version, llave(envuelta)?);
        let claro = llave.abrir(Parte::Nota { uid: &uid, rev }, &f.get::<_, Vec<u8>>(3)?)?;
        let texto = std::str::from_utf8(&claro).map_err(|_| Error::Cripto("formato"))?;
        let datos = json!({ "campos": { "nota": texto }, "alertas": [] });
        let sobre = llave.cifrar_json(Parte::Nota { uid: &uid, rev: rev + 1 }, &datos)?;
        let fecha = |i| f.get::<_, Option<i64>>(i).map(Option::unwrap_or_default);
        tx.execute(
            "INSERT INTO nota VALUES (?, ?, ?, 1, ?, ?, 0, ?, ?, NULL, NULL, NULL, NULL)",
            params![nota, expediente, narrativa, rev + 1, sobre, fecha(6)?, fecha(7)?],
        )?;
    }
    drop(filas);
    drop(consulta);
    let faltan: i64 =
        tx.query_row("SELECT (SELECT COUNT(*) FROM nota1) - (SELECT COUNT(*) FROM nota)", [], |f| f.get(0))?;
    if faltan != 0 {
        return Err(Error::Alterada); // una nota sin la llave de su expediente: mejor no migrar que perderla
    }
    Ok(tx.execute_batch("DROP TABLE nota1")?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::contenido::{self, Bytes};
    use crate::identidad::Identidad;
    use crate::llaves;
    use crate::pruebas::{
        BARATO, CLAVE, abre, codigo, con_todo, dice, en_narrativa, listo, llena, matar_a_medias,
        nada_legible, nombres, propia, sin_candados, texto_de,
    };
    use crate::secciones::{self, Seccion};

    /// Una bóveda con una nota firmada con alerta y un anexo, y un borrador. Devuelve su expediente y las dos.
    fn con_notas(dir: &std::path::Path) -> (Boveda, String, String, String) {
        let (b, p) = llena(dir);
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let borrador = b.notas(&e).unwrap().remove(0).uid;
        let campos = json!({ "nota": "Se fue más tranquila", "riesgo_suicida": true });
        let firmada = b.firmar_nota(&en_narrativa(&b, &e, &campos)).unwrap();
        b.anexar(&firmada, "Aclaración sintética").unwrap();
        (b, e, firmada, borrador)
    }

    fn de(b: &Boveda, e: &str, uid: &str) -> Nota {
        b.notas(e).unwrap().into_iter().find(|n| n.uid == uid).unwrap()
    }

    fn firma(b: &Boveda, e: &str, uid: &str) -> Firma {
        de(b, e, uid).firmada.unwrap().1
    }

    #[test]
    fn del_borrador_a_la_firma_y_los_anexos() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let campos = json!({ "nota": "Primera" });
        let nueva = en_narrativa(&b, &e, &campos);
        let uid = b.guardar_nota(&nueva).unwrap();
        let campos = json!({ "nota": "Segunda", "riesgo_suicida": null });
        let otra = Borrador { uid: Some(&uid), ..en_narrativa(&b, &e, &campos) };
        assert_eq!(b.guardar_nota(&otra).unwrap(), uid);
        let nota = de(&b, &e, &uid);
        assert_eq!((nota.rev, nota.con_alerta, nota.firmada), (2, false, None));
        assert!(nota.creada <= nota.actualizada);
        assert_eq!(Value::Object(nota.contenido.unwrap().campos), campos);
        assert_eq!(b.notas(&e).unwrap().len(), 2, "varias por expediente");
        // Un anexo va en una firmada, y firmar pide lo obligatorio sin cambiar nada.
        assert_eq!(codigo(b.anexar(&uid, "x")), "nota_sin_firmar");
        assert!(matches!(b.firmar_nota(&otra), Err(Error::Campo(id)) if id == "riesgo_suicida"));
        assert_eq!(de(&b, &e, &uid).rev, 2);
        let malo = json!({ "nota": "x", "riesgo_suicida": "quizá" });
        let malo = Borrador { uid: Some(&uid), ..en_narrativa(&b, &e, &malo) };
        assert!(matches!(b.guardar_nota(&malo), Err(Error::Campo(id)) if id == "riesgo_suicida"));

        let campos = json!({ "nota": "Tercera", "riesgo_suicida": true });
        let lista = Borrador { uid: Some(&uid), ..en_narrativa(&b, &e, &campos) };
        b.firmar_nota(&lista).unwrap();
        let nota = de(&b, &e, &uid);
        assert_eq!((nota.rev, nota.con_alerta, nota.firmada.unwrap().1), (3, true, Firma::Verifica));
        let contenido = nota.contenido.unwrap();
        assert_eq!(
            (Value::Object(contenido.campos), contenido.alertas),
            (campos.clone(), vec!["riesgo_suicida".into()])
        );
        assert!(b.ver_paciente(&p.uid).unwrap()[0].alerta);
        // Un borrador tampoco se guarda desde otro expediente.
        let otro = b.guardar_paciente(&crate::pruebas::paciente()).unwrap();
        let otro = b.nuevo_expediente(&[&otro.uid]).unwrap();
        let ajeno = b.guardar_nota(&nueva).unwrap();
        let (antes, eventos) = (b.notas(&e).unwrap(), b.eventos(&Default::default(), 99).unwrap().len());
        let desde_otro = Borrador { uid: Some(&ajeno), expediente: &otro, ..lista };
        assert_eq!(codigo(b.guardar_nota(&desde_otro)), "no_esta");
        assert_eq!(codigo(b.firmar_nota(&desde_otro)), "no_esta");
        assert_eq!(b.eventos(&Default::default(), 99).unwrap().len(), eventos);
        assert_eq!((b.notas(&otro).unwrap(), b.notas(&e).unwrap()), (vec![], antes));
        b.descartar_nota(&ajeno).unwrap();
        // Ya no cambia.
        for codigo in
            [codigo(b.guardar_nota(&lista)), codigo(b.firmar_nota(&lista)), codigo(b.descartar_nota(&uid))]
        {
            assert_eq!(codigo, "nota_firmada");
        }
        assert_eq!(codigo(b.anexar(&uid, " \n")), "anexo_vacio");
        // Lo que se lleva escrito de un anexo se aparta, y al agregarlo ya no hace falta.
        b.guardar_borrador_anexo(&uid, "Un").unwrap();
        assert_eq!(b.borrador_anexo(&uid).unwrap().as_deref(), Some("Un"));
        b.guardar_borrador_anexo(&uid, " ").unwrap();
        assert_eq!(b.borrador_anexo(&uid).unwrap(), None);
        b.guardar_borrador_anexo(&uid, "Uno").unwrap();
        b.anexar(&uid, "Uno").unwrap();
        assert_eq!(b.borrador_anexo(&uid).unwrap(), None);
        b.anexar(&uid, "Dos").unwrap();
        let nota = de(&b, &e, &uid);
        let mut anexos: Vec<_> = nota.anexos.iter().map(|a| a.texto.as_deref().unwrap()).collect();
        anexos.sort_unstable();
        assert_eq!(anexos, ["Dos", "Uno"]);
        assert!(nota.anexos[0].fecha > 1_700_000_000_000);
        assert_eq!(nota.firmada.unwrap().1, Firma::Verifica);
        // La alerta es la de la última firmada.
        let calma = json!({ "nota": "Cuarta", "riesgo_suicida": false });
        std::thread::sleep(std::time::Duration::from_millis(2));
        b.firmar_nota(&en_narrativa(&b, &e, &calma)).unwrap();
        assert!(!b.ver_paciente(&p.uid).unwrap()[0].alerta);

        // Un borrador sí se borra.
        let borrador = b.guardar_nota(&nueva).unwrap();
        b.descartar_nota(&borrador).unwrap();
        assert_eq!(codigo(b.descartar_nota(&borrador)), "no_esta");
        let eventos = b.eventos(&Default::default(), 40).unwrap();
        let hay = |accion: &str| eventos.iter().any(|e| e.accion == accion && !e.objeto.is_empty());
        assert!(
            ["notas.borrador", "notas.firmada", "notas.anexo", "notas.borrar_borrador"].into_iter().all(hay)
        );
        assert_eq!(b.notas(&e).unwrap().len(), 3);
    }

    #[test]
    fn una_nota_firmada_y_sus_anexos_no_se_cambian_ni_se_borran_con_sql() {
        let dir = tempfile::tempdir().unwrap();
        let (b, e, firmada, borrador) = con_notas(dir.path());
        let otro = {
            let p = b.guardar_paciente(&crate::pruebas::paciente()).unwrap();
            b.nuevo_expediente(&[&p.uid]).unwrap()
        };
        let segunda = b.guardar_plantilla(None, propia()).unwrap().uid;
        let antes = b.notas(&e).unwrap();
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        let columnas =
            "uid, expediente, plantilla, version_plantilla, rev, sobre, con_alerta, creada, actualizada";
        for sql in [
            // Cambiarla, columna por columna.
            &*format!("UPDATE nota SET sobre = x'00' WHERE uid = '{firmada}'"),
            &format!("UPDATE OR REPLACE nota SET sobre = x'00' WHERE uid = '{firmada}'"),
            &format!("UPDATE OR IGNORE nota SET con_alerta = 0 WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET rev = rev + 1 WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET creada = 0, actualizada = 0 WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET firmada = 1 WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET firma = x'00' WHERE uid = '{firmada}'"),
            // Volverla borrador.
            &format!(
                "UPDATE nota SET firmada = NULL, sha256 = NULL, firma = NULL, publica = NULL WHERE uid = '{firmada}'"
            ),
            // Moverla a otro expediente, o cambiarle la plantilla o su versión.
            &format!("UPDATE nota SET expediente = '{otro}' WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET plantilla = '{segunda}' WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET version_plantilla = 2 WHERE uid = '{firmada}'"),
            &format!("UPDATE nota SET uid = 'x' WHERE uid = '{firmada}'"),
            // Borrarla, o que otra tome su lugar.
            &format!("DELETE FROM nota WHERE uid = '{firmada}'"),
            "DELETE FROM nota",
            &format!(
                "INSERT OR REPLACE INTO nota ({columnas}) SELECT {columnas} FROM nota WHERE uid = '{firmada}'"
            ),
            &format!("REPLACE INTO nota SELECT * FROM nota WHERE uid = '{firmada}'"),
            &format!(
                "INSERT INTO nota SELECT * FROM nota WHERE uid = '{firmada}' ON CONFLICT DO UPDATE SET rev = 9"
            ),
            &format!("UPDATE OR REPLACE nota SET uid = '{firmada}' WHERE uid = '{borrador}'"),
            &format!("UPDATE nota SET expediente = '{otro}' WHERE uid = '{borrador}'"),
            // Los anexos.
            "UPDATE anexo SET sobre = x'00'",
            "UPDATE OR REPLACE anexo SET fecha = 0",
            &format!("UPDATE anexo SET nota = '{borrador}'"),
            "UPDATE anexo SET uid = 'x'",
            "DELETE FROM anexo",
            "INSERT OR REPLACE INTO anexo SELECT uid, nota, 0, x'00' FROM anexo",
            &format!("INSERT INTO anexo VALUES ('x', '{borrador}', 0, x'00')"),
        ] {
            let error = b.con.execute(sql, []).err().and_then(|e| e.sqlite_extended_error_code());
            assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
            assert_eq!(b.notas(&e).unwrap(), antes, "{sql}");
        }
        for tabla in ["nota", "anexo", "plantilla", "version_plantilla"] {
            let rowid = b.con.prepare(&format!("SELECT rowid FROM {tabla}"));
            assert!(rowid.is_err(), "{tabla}: sin otra forma de reemplazar una fila");
        }
        // Un borrador sí se puede reescribir: los candados son solo de las firmadas.
        b.con.execute("UPDATE nota SET actualizada = 1 WHERE uid = ?", [&borrador]).unwrap();
        // Una firma a medias tampoco entra.
        assert!(b.con.execute("UPDATE nota SET firmada = 1 WHERE uid = ?", [&borrador]).is_err());
    }

    #[test]
    fn sin_los_candados_la_firma_delata_cualquier_cambio() {
        let dir = tempfile::tempdir().unwrap();
        let (b, e, firmada, borrador) = con_notas(dir.path());
        let otra = b
            .firmar_nota(&en_narrativa(&b, &e, &json!({ "nota": "Otra", "riesgo_suicida": false })))
            .unwrap();
        sin_candados(&b);
        let con = |sql: &str| {
            b.con.execute_batch("SAVEPOINT prueba").unwrap();
            b.con.execute(sql, [&firmada]).unwrap();
            let nota = de(&b, &e, &firmada);
            b.con.execute_batch("ROLLBACK TO prueba; RELEASE prueba").unwrap();
            (nota.firmada.unwrap().1, nota.contenido.is_some())
        };
        let de_otra = |columnas: &str| {
            format!(
                "UPDATE nota SET ({columnas}) = (SELECT {columnas} FROM nota WHERE uid = '{otra}') WHERE uid = ?"
            )
        };
        assert_eq!(con("UPDATE nota SET con_alerta = 1 WHERE uid = ?"), (Firma::Verifica, true));
        // El sobre de otra nota, aunque traiga su propia firma: su lugar es otro.
        assert_eq!(con(&de_otra("sobre, sha256, firma, publica, rev")), (Firma::NoVerifica, false));
        assert_eq!(con(&de_otra("firma, publica")), (Firma::NoVerifica, true));
        assert_eq!(con("UPDATE nota SET rev = rev + 1 WHERE uid = ?"), (Firma::NoVerifica, false));
        assert_eq!(con("UPDATE nota SET sha256 = zeroblob(32) WHERE uid = ?"), (Firma::NoVerifica, true));
        assert_eq!(con("UPDATE nota SET firma = zeroblob(64) WHERE uid = ?"), (Firma::NoVerifica, true));
        assert_eq!(con("UPDATE nota SET firma = x'00' WHERE uid = ?"), (Firma::NoVerifica, true));
        assert_eq!(con("UPDATE nota SET publica = zeroblob(32) WHERE uid = ?"), (Firma::NoVerifica, true));

        // Firmada otra vez por alguien más, que además tuviera la llave del expediente.
        let (exp, llave) = b.llave_de(&e).unwrap();
        let (uid, ajena) = (leer_uid(&firmada).unwrap(), Identidad::nueva());
        let sobre = llave.cifrar_json(Parte::Nota { uid: &uid, rev: 1 }, &Contenido::default()).unwrap();
        let datos = NotaFirmada { expediente: &exp, nota: &uid, rev: 1, sobre: &sobre, adjuntos: &[] };
        let firma_ajena = ajena.firmar_nota(&datos);
        assert!(datos.verifica(&ajena.publica_firma, &firma_ajena));
        b.con
            .execute(
                "UPDATE nota SET sobre = ?, sha256 = ?, firma = ?, publica = ? WHERE uid = ?",
                params![sobre, sodio::sha256(&sobre), firma_ajena, ajena.publica_firma, firmada],
            )
            .unwrap();
        assert_eq!(firma(&b, &e, &firmada), Firma::NoVerifica, "la llave no es la de la cuenta");
        assert_eq!(firma(&b, &e, &otra), Firma::Verifica, "una dañada no mancha a las demás");
        assert_eq!(de(&b, &e, &borrador).firmada, None);

        // Un anexo que no abre se dice, y la nota sigue ahí.
        b.con.execute("UPDATE anexo SET sobre = x'00'", []).unwrap();
        assert_eq!(de(&b, &e, &firmada).anexos[0].texto, None);
    }

    #[test]
    fn no_poder_comprobar_no_es_lo_mismo_que_no_verificar() {
        let dir = tempfile::tempdir().unwrap();
        let (b, e, firmada, _) = con_notas(dir.path());
        assert_eq!(firma(&b, &e, &firmada), Firma::Verifica);
        // La firma cubre exactamente este sobre, pero no se puede leer: falta la llave con que se cifró.
        let (exp, _) = b.llave_de(&e).unwrap();
        let otra = LlaveExpediente::de(exp, 2, llaves::nueva());
        let sobre = b.cifrar(otra.llave(), &contexto_llave(&leer_uid(&e).unwrap(), 2));
        b.con.execute("INSERT INTO llave_expediente VALUES (?, 2, ?)", params![e, sobre]).unwrap();
        let nota = de(&b, &e, &firmada);
        assert_eq!((nota.firmada.unwrap().1, nota.contenido), (Firma::SinComprobar, None));
        b.con.execute("DELETE FROM llave_expediente WHERE version = 2", []).unwrap();
        // Sin la identidad de la cuenta no hay contra qué comparar.
        b.con.execute("UPDATE cuenta SET privada = x'00'", []).unwrap();
        assert_eq!(firma(&b, &e, &firmada), Firma::SinComprobar);
        assert!(de(&b, &e, &firmada).contenido.is_some());
        assert_eq!(
            codigo(b.firmar_nota(&en_narrativa(&b, &e, &json!({ "nota": "x", "riesgo_suicida": false })))),
            "formato"
        );
    }

    const FRASE: &str = "muestra sintética sin datos reales";
    /// La privada de quien firma en `nota-de-monali`, sintética como todo lo demás.
    const PRIVADA: Llave = [5; 32];

    fn muestra(nombre: &str) -> String {
        format!("{}/tests/muestras/{nombre}.monali", env!("CARGO_MANIFEST_DIR"))
    }

    /// La nota de `con_todo`, con sus adjuntos y los de su expediente, firmados como los firma el programa, en un paquete que abre
    /// `frontend/src/export/lite.test.ts` con el código de Monali. Con MONALI_MUESTRA_BASE=1 lo escribe
    /// (`make lite-muestras`).
    #[test]
    fn muestra_de_una_nota_firmada_para_monali() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = con_todo(&b, &p);
        let nota = b.notas(&e).unwrap().into_iter().find(|n| n.firmada.is_some()).unwrap();
        let (exp, llave) = b.llave_de(&e).unwrap();
        let sobre = |sql: &str| b.con.query_row(sql, [&nota.uid], |f| f.get::<_, Vec<u8>>(0)).unwrap();
        let b64 = |sql: &str| serde_json::to_value(Bytes(sobre(sql))).unwrap();
        let fecha = "2026-11-20T18:00:00Z";
        let publica = b64("SELECT publica FROM nota WHERE uid = ?");
        let fuente = b.plantilla(&nota.plantilla, nota.version).unwrap().plantilla.a_fuente().unwrap();
        let (_, firma) = nota.firmada.unwrap();
        assert_eq!(firma, Firma::Verifica);
        // Los del expediente y los de esta nota: los de un borrador no se exportan sin él, ni los de un anexo que
        // todavía no se agrega.
        let (mut adjuntos, mut contenidos) = (vec![], std::collections::BTreeMap::new());
        let mut consulta = b
            .con
            .prepare(
                "SELECT uid, nota, anexo, archivado IS NOT NULL, meta, firma, publica, contenido FROM adjunto
                 WHERE nota IS NULL OR nota = ? AND (anexo IS NULL OR anexo IN (SELECT uid FROM anexo))
                 ORDER BY id",
            )
            .unwrap();
        let mut filas = consulta.query([&nota.uid]).unwrap();
        while let Some(f) = filas.next().unwrap() {
            let texto = |i| f.get::<_, Option<String>>(i).unwrap();
            let bytes = |i| f.get::<_, Vec<u8>>(i).unwrap();
            adjuntos.push(json!({
                "uid": texto(0), "nota": texto(1), "anexo": texto(2), "autor": 1, "fecha": fecha,
                "archivado": f.get::<_, bool>(3).unwrap().then_some(fecha), "tamano": bytes(7).len(),
                "meta": Bytes(bytes(4)), "firma": Bytes(bytes(5)), "autor_firma_publica": Bytes(bytes(6)),
            }));
            contenidos.insert(leer_uid(&texto(0).unwrap()).unwrap(), bytes(7));
        }
        let anexo = &nota.anexos[0].uid;
        let de = |nota: Value, anexo: Value| -> Vec<&Value> {
            adjuntos.iter().filter(|a| a["nota"] == nota && a["anexo"] == anexo).collect()
        };
        let (suyos, del_anexo) = (de(json!(nota.uid), Value::Null), de(json!(nota.uid), json!(anexo)));
        assert_eq!((adjuntos.len(), suyos.len(), del_anexo.len()), (5, 2, 1));
        let expediente = json!({
            "uid": e, "pacientes": [1], "creado": fecha, "secciones": {}, "historial": [], "adjuntos": adjuntos,
            "llaves_abiertas": { (llave.key_id()): Bytes(llave.llave().to_vec()) },
            "pruebas": [], "consentimientos": [], "tareas": [],
            "notas": [{
                "uid": nota.uid, "autor": 1, "plantilla": 7, "version_plantilla": 1, "rev": nota.rev,
                "sobre": b64("SELECT sobre FROM nota WHERE uid = ?"), "con_alerta": nota.con_alerta,
                "firmada": true, "fecha_firma": fecha, "sha256": llaves::hex(&sobre("SELECT sha256 FROM nota WHERE uid = ?")),
                "firma_autor": b64("SELECT firma FROM nota WHERE uid = ?"), "autor_firma_publica": publica,
                "creada": fecha, "actualizada": fecha, "adjuntos": suyos,
                "anexos": [{
                    "uid": anexo, "autor": 1, "fecha": fecha, "adjuntos": del_anexo,
                    "sobre": b64("SELECT sobre FROM anexo WHERE nota = ?"),
                }],
            }],
        });
        let capa_a = json!({
            "pacientes": [], "tipos": [], "citas": [], "pagos": [], "gastos": [], "salas": [], "yo": 1,
            "personas": [{ "id": 1, "nombre": "Mariana Sintética", "firma_publica": publica }],
            "plantillas": [{
                "id": 11, "plantilla": 7, "clave": "bitacora_onirica", "tipo": "nota", "version": 1,
                "propia": true, "fuente": fuente,
            }],
        });
        let contenido = contenido::Contenido {
            manifiesto: json!({ "app": "lite" }).as_object().unwrap().clone(),
            capa_a: serde_json::from_value(capa_a).unwrap(),
            expedientes: vec![serde_json::from_value(expediente).unwrap()],
            adjuntos: contenidos,
            plantillas: Default::default(),
            otras: Default::default(),
        };
        assert_eq!(exp.to_string(), e);
        let paquete = contenido.escribir(FRASE, BARATO).unwrap();
        if std::env::var_os("MONALI_MUESTRA_BASE").is_some() {
            std::fs::write(muestra("nota-de-lite"), paquete).unwrap();
        }
    }

    /// Al revés: una nota firmada con el código de Monali verifica aquí, con su lugar, su llave, su anexo y sus
    /// adjuntos, que también verifican uno por uno.
    #[test]
    fn una_nota_firmada_en_monali_verifica_en_lite() {
        let paquete = std::fs::read(muestra("nota-de-monali")).expect("falta la muestra: make lite-muestras");
        let c = contenido::Contenido::leer(&paquete, FRASE).unwrap();
        let (x, dir) = (&c.expedientes[0], tempfile::tempdir().unwrap());
        let (n, llave) = (&x.notas[0], x.llave_de(&x.notas[0].sobre.0).unwrap().unwrap());
        let (b, p) = llena(dir.path());
        b.con.execute("UPDATE cuenta SET privada = ?", [b.cifrar(&PRIVADA, "user-private-key")]).unwrap();
        let uid = x.uid.to_string();
        let envuelta = b.cifrar(llave.llave(), &contexto_llave(&x.uid, 1));
        let bytes = |b: &Option<Bytes>| b.as_ref().unwrap().0.clone();
        let sha: Vec<u8> = {
            let h = n.sha256.as_ref().unwrap();
            (0..32).map(|i| u8::from_str_radix(&h[2 * i..2 * i + 2], 16).unwrap()).collect()
        };
        let campos = json!({});
        let narrativa = en_narrativa(&b, &uid, &campos).plantilla;
        b.con.execute("INSERT INTO expediente VALUES (?, 0)", [&uid]).unwrap();
        b.con.execute("INSERT INTO integrante VALUES (?, ?)", [&uid, &p.uid]).unwrap();
        b.con.execute("INSERT INTO llave_expediente VALUES (?, 1, ?)", params![uid, envuelta]).unwrap();
        b.con
            .execute(
                "INSERT INTO nota VALUES (?, ?, ?, 1, ?, ?, ?, 0, 0, NULL, NULL, NULL, NULL)",
                params![n.uid.to_string(), uid, narrativa, n.rev, n.sobre.0, n.con_alerta],
            )
            .unwrap();
        // Los candados solo dejan entrar los adjuntos antes de la firma o del anexo.
        let poner = |de_anexo: bool| {
            for a in x.adjuntos.iter().filter(|a| a.anexo.is_some() == de_anexo) {
                let lugar = |u: &Option<Uid>| u.as_ref().map(Uid::to_string);
                b.con
                    .execute(
                        "INSERT INTO adjunto VALUES (NULL, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                        params![
                            a.uid.to_string(),
                            uid,
                            lugar(&a.nota),
                            lugar(&a.anexo),
                            a.archivado.as_ref().map(|_| 1),
                            a.meta.0,
                            bytes(&a.firma),
                            bytes(&a.autor_firma_publica),
                            c.adjuntos[&a.uid]
                        ],
                    )
                    .unwrap();
            }
        };
        poner(false);
        b.con
            .execute(
                "UPDATE nota SET firmada = 1, sha256 = ?, firma = ?, publica = ? WHERE uid = ?",
                params![sha, bytes(&n.firma_autor), bytes(&n.autor_firma_publica), n.uid.to_string()],
            )
            .unwrap();
        poner(true);
        let a = &n.anexos[0];
        b.con
            .execute(
                "INSERT INTO anexo VALUES (?, ?, 0, ?)",
                params![a.uid.to_string(), n.uid.to_string(), a.sobre.0],
            )
            .unwrap();

        let nota = b.notas(&uid).unwrap().remove(0);
        assert_eq!(nota.firmada, Some((1, Firma::Verifica)));
        let contenido = nota.contenido.unwrap();
        assert_eq!(contenido.campos["motivo"], "Durmió **mejor**");
        assert_eq!((contenido.alertas, nota.con_alerta), (vec!["horas".to_owned()], true));
        assert_eq!(nota.anexos[0].texto.as_deref(), Some("Aclaración sintética"));
        assert_eq!(nombres(&nota.adjuntos), ["dibujo sintético.pdf", "estudio sintético.pdf"]);
        assert_eq!(nombres(&nota.anexos[0].adjuntos), ["carta sintética.pdf"]);
        let adjuntos = b.adjuntos(&uid).unwrap();
        assert_eq!((adjuntos.len(), adjuntos.iter().filter(|a| a.archivado.is_some()).count()), (4, 1));
        for a in &adjuntos {
            assert_eq!(dice(&b, &a.uid).unwrap(), a.nombre.as_deref().unwrap());
        }
        // Con otra cuenta no: la llave no es la suya.
        let ajena = b.cifrar(Identidad::nueva().privada(), "user-private-key");
        b.con.execute("UPDATE cuenta SET privada = ?", [ajena]).unwrap();
        assert_eq!(firma(&b, &uid, &n.uid.to_string()), Firma::NoVerifica);
        assert!(adjuntos.iter().all(|a| codigo(b.abrir_adjunto(&a.uid).map(drop)) == "adjunto_firma"));
    }

    /// Lo que corre el proceso que se va a matar: escribe y espera. Suelto no hace nada.
    #[test]
    fn hijo_que_escribe_y_espera() {
        let Some(dir) = std::env::var_os("MONALI_PRUEBA_HIJO") else { return };
        let b = abre(dir.as_ref(), CLAVE).unwrap();
        let p = b.pacientes().unwrap().remove(0);
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let uid = b.notas(&e).unwrap().remove(0).uid;
        let campos = json!({ "nota": "Lo último que alcanzó a guardarse" });
        b.guardar_nota(&Borrador { uid: Some(&uid), ..en_narrativa(&b, &e, &campos) }).unwrap();
        let a_medias = secciones::Contenido { texto: "Una sección a medias".into(), ..Default::default() };
        b.guardar_borrador(&e, Seccion::Historia, &a_medias).unwrap();
        listo(dir.as_ref());
    }

    #[test]
    fn matar_el_programa_conserva_lo_que_ya_se_guardo_solo() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        drop(b);
        matar_a_medias("notas::tests::hijo_que_escribe_y_espera", dir.path());
        nada_legible(dir.path());

        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(texto_de(&b, &e), "Lo último que alcanzó a guardarse");
        assert_eq!(b.borrador(&e, Seccion::Historia).unwrap().unwrap().texto, "Una sección a medias");
        assert!(b.versiones(&e, Seccion::Historia).unwrap().is_empty(), "no crea versiones por sí solo");
        assert!(matches!(b.verificar_bitacora().unwrap(), crate::bitacora::Estado::Integra(_)));
    }
}
