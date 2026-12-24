//! Los adjuntos: PDF, JPEG y PNG de un expediente, de una nota o de un anexo. Cada uno va cifrado y firmado, con
//! los sobres y las firmas de Monali. Los de una nota firmada y los de un anexo guardado ya no se tocan
//! (`esquema/v2.sql`).

use std::fs::File;
use std::io::{Error as ErrorDeArchivo, ErrorKind, Read};
use std::path::Path;

use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};
use zeroize::Zeroizing;

use crate::base::{Boveda, ahora};
use crate::bitacora::Accion;
use crate::expediente::{LlaveExpediente, Padre, Parte};
use crate::identidad::AdjuntoFirmado;
use crate::llaves::Uid;
use crate::notas::{Firmas, leer_uid};
use crate::{Error, Resultado, disco, tipos};

/// El mismo límite que Monali.
pub const MAXIMO: u64 = 10 * 1024 * 1024;

#[derive(Clone, Debug, PartialEq)]
pub struct Adjunto {
    pub uid: String,
    /// De qué nota es. `None`: del expediente.
    pub nota: Option<String>,
    /// De qué anexo de esa nota, aunque todavía se esté escribiendo.
    pub anexo: Option<String>,
    /// Milisegundos UTC.
    pub fecha: i64,
    pub archivado: Option<i64>,
    /// Bytes.
    pub tamano: i64,
    /// `None` si no abre.
    pub nombre: Option<String>,
}

/// A qué se le agrega un adjunto.
#[derive(Clone, Copy)]
pub enum Destino<'a> {
    Expediente(&'a str),
    /// Una nota sin firmar.
    Nota(&'a str),
    /// El anexo que se está escribiendo para esta nota firmada.
    Anexo(&'a str),
}

/// Un adjunto descifrado, listo para guardar una copia. Al soltarlo se borra de la memoria.
pub struct Abierto {
    uid: String,
    /// Un nombre que sirve en cualquier sistema.
    pub nombre: String,
    contenido: Zeroizing<Vec<u8>>,
}

/// Lo que va dentro del sobre, igual que en Monali.
#[derive(Serialize, Deserialize)]
struct Meta {
    nombre: String,
    tipo: String,
}

fn padre<'a>(nota: Option<&'a Uid>, anexo: Option<&'a Uid>) -> Padre<'a> {
    match (nota, anexo) {
        (Some(nota), Some(uid)) => Padre::Anexo { nota, uid },
        (Some(nota), None) => Padre::Nota(nota),
        (None, _) => Padre::Expediente,
    }
}

/// Lee un archivo que cabe. El tamaño se revisa antes; y otra vez al leer, por si creció.
fn leer(ruta: &Path) -> Resultado<Zeroizing<Vec<u8>>> {
    let datos = ruta.metadata()?;
    if !datos.is_file() {
        return Err(ErrorDeArchivo::from(ErrorKind::InvalidInput).into());
    }
    let cabe = |largo: u64| match largo {
        0 => Err(Error::Dato("adjunto_vacio")),
        _ if largo > MAXIMO => Err(Error::Dato("adjunto_grande")),
        _ => Ok(()),
    };
    cabe(datos.len())?;
    let mut contenido = Zeroizing::new(Vec::with_capacity(datos.len() as usize + 1));
    File::open(ruta)?.take(MAXIMO + 1).read_to_end(&mut contenido)?;
    cabe(contenido.len() as u64)?;
    Ok(contenido)
}

impl Boveda {
    /// Cifra, firma y guarda un archivo. El original se queda donde estaba. Devuelve el uid del adjunto.
    pub fn adjuntar(&self, destino: Destino<'_>, ruta: &Path) -> Resultado<String> {
        let nombre = ruta.file_name().ok_or(ErrorDeArchivo::from(ErrorKind::InvalidInput))?;
        let nombre = nombre.to_string_lossy().into_owned();
        let contenido = leer(ruta)?;
        let tipo = tipos::revisar(&nombre, &contenido)?.to_owned();
        self.juntos(|| {
            let (expediente, nota, anexo) = match destino {
                Destino::Expediente(uid) => (uid.to_owned(), None, None),
                Destino::Nota(nota) => (self.borrador_de(nota)?.0, Some(leer_uid(nota)?), None),
                Destino::Anexo(nota) => match self.lugar(nota)? {
                    (_, _, false) => return Err(Error::Dato("nota_sin_firmar")),
                    (e, ..) => (e, Some(leer_uid(nota)?), Some(self.anexo_en_curso(nota)?)),
                },
            };
            let (exp, llave) = self.llave_de(&expediente)?;
            let (uid, yo) = (Uid::nuevo(), self.identidad()?);
            let de = padre(nota.as_ref(), anexo.as_ref());
            let meta = llave.cifrar_json(Parte::AdjuntoMeta { uid: &uid, de }, &Meta { nombre, tipo })?;
            let contenido = llave.cifrar(Parte::AdjuntoContenido { uid: &uid, de }, &contenido);
            let firma = yo.firmar_adjunto(&AdjuntoFirmado {
                expediente: &exp,
                nota: nota.as_ref(),
                anexo: anexo.as_ref(),
                adjunto: &uid,
                meta: &meta,
                contenido: &contenido,
            });
            let (uid, texto) = (uid.to_string(), |u: Option<Uid>| u.map(|u| u.to_string()));
            self.con.execute(
                "INSERT INTO adjunto VALUES (NULL, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)",
                params![
                    uid,
                    expediente,
                    texto(nota),
                    texto(anexo),
                    ahora(),
                    meta,
                    firma,
                    yo.publica_firma,
                    contenido
                ],
            )?;
            disco::paso("adjuntar: sin confirmar")?;
            self.registrar(Accion::Adjuntar, &uid, &[])?;
            Ok(uid)
        })
    }

    /// Todos los de un expediente, también los de sus notas y anexos, del más viejo al más nuevo. No lee lo que
    /// traen. Queda en la bitácora.
    pub fn adjuntos(&self, expediente: &str) -> Resultado<Vec<Adjunto>> {
        self.juntos(|| {
            let llave = self.llave_de(expediente)?.1;
            let adjuntos = self.adjuntos_de(&llave, "expediente", expediente)?;
            self.registrar(Accion::ExpedienteVer, expediente, &[("adjuntos", adjuntos.len() as i64)])?;
            Ok(adjuntos)
        })
    }

    /// `columna`: `expediente` o `nota`.
    pub(crate) fn adjuntos_de(
        &self,
        llave: &LlaveExpediente,
        columna: &'static str,
        uid: &str,
    ) -> Resultado<Vec<Adjunto>> {
        // `length` de un BLOB no lo lee.
        let mut consulta = self.con.prepare(&format!(
            "SELECT uid, nota, anexo, fecha, archivado, length(contenido), meta FROM adjunto
             WHERE {columna} = ? ORDER BY fecha, uid"
        ))?;
        let filas = consulta.query_map([uid], |f| {
            let adjunto = Adjunto {
                uid: f.get(0)?,
                nota: f.get(1)?,
                anexo: f.get(2)?,
                fecha: f.get(3)?,
                archivado: f.get(4)?,
                tamano: f.get(5)?,
                nombre: None,
            };
            Ok((adjunto, f.get::<_, Vec<u8>>(6)?))
        })?;
        filas
            .map(|fila| {
                let (mut a, meta) = fila?;
                let lugar = |u: &Option<String>| u.as_deref().map(leer_uid).transpose();
                let (uid, nota, anexo) = (leer_uid(&a.uid)?, lugar(&a.nota)?, lugar(&a.anexo)?);
                let parte = Parte::AdjuntoMeta { uid: &uid, de: padre(nota.as_ref(), anexo.as_ref()) };
                a.nombre = llave.abrir_json(parte, &meta).ok().map(|m: Meta| m.nombre);
                Ok(a)
            })
            .collect()
    }

    /// Las firmas de los adjuntos de una nota, que la de la nota cubre. Los de sus anexos no van.
    pub(crate) fn firmas_de_adjuntos(&self, nota: &str) -> Resultado<Firmas> {
        let mut consulta =
            self.con.prepare("SELECT uid, firma FROM adjunto WHERE nota = ? AND anexo IS NULL")?;
        let filas = consulta.query_map([nota], |f| Ok((f.get::<_, String>(0)?, f.get::<_, Vec<u8>>(1)?)))?;
        filas
            .map(|fila| {
                let (uid, firma) = fila?;
                Ok((leer_uid(&uid)?, firma.try_into().ok()))
            })
            .collect()
    }

    /// Descifra un adjunto, si es exactamente el que se firmó y sigue en su lugar.
    pub fn abrir_adjunto(&self, adjunto: &str) -> Resultado<Abierto> {
        let consulta = "SELECT a.expediente, a.nota, a.anexo, a.meta, a.firma, a.publica, a.contenido
             FROM adjunto a JOIN expediente_visible e ON e.uid = a.expediente WHERE a.uid = ?";
        let fila = self.con.query_row(consulta, [adjunto], |f| {
            let lugar: (String, Option<String>, Option<String>) = (f.get(0)?, f.get(1)?, f.get(2)?);
            let sobres: [Vec<u8>; 4] = [f.get(3)?, f.get(4)?, f.get(5)?, f.get(6)?];
            Ok((lugar, sobres))
        });
        let ((expediente, nota, anexo), [meta, firma, publica, contenido]) =
            fila.optional()?.ok_or(Error::NoEsta)?;
        let lugar = |u: Option<String>| u.as_deref().map(leer_uid).transpose();
        let (uid, nota, anexo) = (leer_uid(adjunto)?, lugar(nota)?, lugar(anexo)?);
        let (exp, llave) = self.llave_de(&expediente)?;
        let mia = self.identidad()?.publica_firma;
        let firmado = AdjuntoFirmado {
            expediente: &exp,
            nota: nota.as_ref(),
            anexo: anexo.as_ref(),
            adjunto: &uid,
            meta: &meta,
            contenido: &contenido,
        };
        if publica != mia || !firma.try_into().is_ok_and(|firma| firmado.verifica(&mia, &firma)) {
            return Err(Error::Dato("adjunto_firma"));
        }
        let de = padre(nota.as_ref(), anexo.as_ref());
        let Meta { nombre, .. } = llave.abrir_json(Parte::AdjuntoMeta { uid: &uid, de }, &meta)?;
        let contenido = llave.abrir(Parte::AdjuntoContenido { uid: &uid, de }, &contenido)?;
        // Un paquete de otro programa podría traer cualquier cosa: se vuelve a ver qué es.
        let nombre = tipos::para_entregar(&nombre, &contenido)?;
        Ok(Abierto { uid: adjunto.into(), nombre, contenido })
    }

    /// Guarda una copia **sin cifrar** donde diga la persona. Queda en la bitácora, aunque la copia falle.
    pub fn descargar(&self, adjunto: &Abierto, ruta: &Path) -> Resultado<()> {
        self.registrar(Accion::AdjuntoDescarga, &adjunto.uid, &[])?;
        disco::entregar(ruta, &adjunto.contenido)
    }

    /// Uno del expediente se archiva: se sigue viendo y descargando, y no hay vuelta atrás. Uno de una nota sin
    /// firmar o de un anexo que se está escribiendo se borra. Los demás no se tocan.
    pub fn quitar_adjunto(&self, adjunto: &str) -> Resultado<()> {
        self.juntos(|| {
            let consulta = "SELECT a.nota IS NULL, a.archivado IS NOT NULL,
                 EXISTS (SELECT 1 FROM anexo x WHERE x.uid = a.anexo)
                   OR a.anexo IS NULL AND EXISTS (SELECT 1 FROM nota n WHERE n.uid = a.nota AND n.firmada IS NOT NULL)
                 FROM adjunto a JOIN expediente_visible e ON e.uid = a.expediente WHERE a.uid = ?";
            let fila = self.con.query_row(consulta, [adjunto], |f| Ok((f.get(0)?, f.get(1)?, f.get(2)?)));
            let (sql, accion) = match fila.optional()?.ok_or(Error::NoEsta)? {
                (_, true, _) => return Err(Error::Dato("adjunto_archivado")),
                (_, _, true) => return Err(Error::Dato("nota_firmada")),
                (true, ..) => {
                    ("UPDATE adjunto SET archivado = ?2 WHERE uid = ?1", Accion::AdjuntoArchivar)
                }
                (false, ..) => ("DELETE FROM adjunto WHERE uid = ?1 AND ?2", Accion::AdjuntoQuitar),
            };
            self.con.execute(sql, params![adjunto, ahora()])?;
            self.registrar(accion, adjunto, &[])
        })
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::path::PathBuf;
    use std::time::Instant;

    use serde_json::json;

    use super::*;
    use crate::bitacora::Estado;
    use crate::notas::{Borrador, Firma, Nota};
    use crate::pruebas::{
        CLAVE, NOTA, abre, adjunta, codigo, dice, en_cada_paso, en_narrativa, listo, llena, matar_a_medias,
        nada_legible, nombres, nota_de, sin_candados,
    };

    /// Una bóveda con un expediente que tiene de todo. `[suelto, de borrador, de nota, de anexo, por anexar]`.
    struct Puesto {
        b: Boveda,
        e: String,
        borrador: String,
        firmada: String,
        uids: [String; 5],
    }

    fn puesto(dir: &Path) -> Puesto {
        let (b, p) = llena(dir);
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let borrador = b.notas(&e).unwrap().remove(0).uid;
        let mas = |destino: Destino<'_>, nombre: &str| {
            adjunta(&b, destino, &format!("{nombre}.pdf"), nombre).unwrap()
        };
        let (suelto, de_borrador) =
            (mas(Destino::Expediente(&e), "suelto"), mas(Destino::Nota(&borrador), "de borrador"));
        let campos = json!({ "nota": "x", "riesgo_suicida": false });
        let nota = en_narrativa(&b, &e, &campos);
        let uid = b.guardar_nota(&nota).unwrap();
        let de_nota = mas(Destino::Nota(&uid), "de nota");
        mas(Destino::Nota(&uid), "otro de nota");
        let firmada = b.firmar_nota(&Borrador { uid: Some(&uid), ..nota }).unwrap();
        let de_anexo = mas(Destino::Anexo(&firmada), "de anexo");
        b.anexar(&firmada, "Aclaración").unwrap();
        let por_anexar = mas(Destino::Anexo(&firmada), "por anexar");
        let uids = [suelto, de_borrador, de_nota, de_anexo, por_anexar];
        Puesto { b, e, borrador, firmada, uids }
    }

    fn nota(p: &Puesto, uid: &str) -> Nota {
        p.b.notas(&p.e).unwrap().into_iter().find(|n| n.uid == uid).unwrap()
    }

    fn archivo(dir: &Path, nombre: &str, datos: &[u8]) -> PathBuf {
        let ruta = dir.join(nombre);
        fs::write(&ruta, datos).unwrap();
        ruta
    }

    #[test]
    fn cada_adjunto_va_en_su_lugar_y_se_entrega_como_llego() {
        let dir = tempfile::tempdir().unwrap();
        let p = puesto(dir.path());
        let (b, [suelto, de_borrador, de_nota, de_anexo, por_anexar]) = (&p.b, &p.uids);
        assert_eq!(b.adjuntos(&p.e).unwrap().len(), 6);
        assert_eq!(nombres(&nota(&p, &p.borrador).adjuntos), ["de borrador.pdf"]);
        let firmada = nota(&p, &p.firmada);
        assert_eq!(firmada.firmada.unwrap().1, Firma::Verifica);
        assert_eq!(nombres(&firmada.adjuntos), ["de nota.pdf", "otro de nota.pdf"]);
        assert_eq!(nombres(&firmada.anexos[0].adjuntos), ["de anexo.pdf"]);
        assert_eq!(nombres(&firmada.por_anexar), ["por anexar.pdf"]);
        for (uid, texto) in p.uids.iter().zip(["suelto", "de borrador", "de nota", "de anexo", "por anexar"])
        {
            assert_eq!(dice(b, uid).unwrap(), texto);
        }

        // El suelto se archiva: se sigue viendo y entregando, y no hay vuelta atrás.
        b.quitar_adjunto(suelto).unwrap();
        let visto = b.adjuntos(&p.e).unwrap().into_iter().find(|a| a.uid == *suelto).unwrap();
        assert!(visto.archivado.is_some() && visto.tamano > 0);
        assert_eq!(dice(b, suelto).unwrap(), "suelto");
        assert_eq!(codigo(b.quitar_adjunto(suelto)), "adjunto_archivado");
        // Los firmados no se tocan, y a la nota ya no se le agregan.
        assert_eq!(codigo(b.quitar_adjunto(de_nota)), "nota_firmada");
        assert_eq!(codigo(b.quitar_adjunto(de_anexo)), "nota_firmada");
        assert_eq!(codigo(adjunta(b, Destino::Nota(&p.firmada), "x.pdf", "x")), "nota_firmada");
        assert_eq!(codigo(adjunta(b, Destino::Anexo(&p.borrador), "x.pdf", "x")), "nota_sin_firmar");
        // Los de algo sin firmar sí se quitan, solos o con lo que se descarta.
        b.quitar_adjunto(de_borrador).unwrap();
        assert_eq!(codigo(b.quitar_adjunto(de_borrador)), "no_esta");
        let con_borrador = adjunta(b, Destino::Nota(&p.borrador), "x.pdf", "x").unwrap();
        b.descartar_nota(&p.borrador).unwrap();
        b.guardar_borrador_anexo(&p.firmada, "a medias").unwrap();
        b.descartar_anexo(&p.firmada).unwrap();
        assert_eq!(b.borrador_anexo(&p.firmada).unwrap(), None);
        for uid in [&con_borrador, por_anexar] {
            assert_eq!(codigo(b.abrir_adjunto(uid).map(drop)), "no_esta");
        }
        let quedan = b.adjuntos(&p.e).unwrap();
        assert_eq!(nombres(&quedan), ["de anexo.pdf", "de nota.pdf", "otro de nota.pdf", "suelto.pdf"]);
        // Cada cosa quedó en la bitácora, que no admite un nombre.
        let eventos = b.eventos(&Default::default(), 99).unwrap();
        for (accion, veces) in
            [("adjunto", 7), ("adjunto_descarga", 6), ("adjunto_archivar", 1), ("adjunto_quitar", 1)]
        {
            let accion = format!("expedientes.{accion}");
            let hay: Vec<_> = eventos.iter().filter(|e| e.accion == accion).collect();
            assert_eq!(hay.len(), veces, "{accion}");
            assert!(hay.iter().all(|e| Uid::leer(&e.objeto).is_some() && e.datos == "{}"));
        }
    }

    #[test]
    fn se_rechaza_lo_que_engana_lo_vacio_lo_enorme_y_lo_que_no_se_lee() {
        let (dir, fuera) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let agrega = |ruta: &Path| b.adjuntar(Destino::Expediente(&e), ruta);
        let con = |nombre: &str, datos: &[u8]| codigo(agrega(&archivo(fuera.path(), nombre, datos)));
        assert_eq!(con("programa.pdf", b"MZ\x90\0"), "tipo_no_permitido");
        assert_eq!(con("foto.png", b"%PDF-1.7"), "extension_no_coincide");
        assert_eq!(con("vacio.pdf", b""), "adjunto_vacio");
        // El límite, por los dos lados.
        let mut justo = vec![b'x'; MAXIMO as usize];
        justo[..5].copy_from_slice(b"%PDF-");
        assert_eq!(con("justo.pdf", &justo), "");
        justo.push(b'x');
        assert_eq!(con("pasado.pdf", &justo), "adjunto_grande");
        // El tamaño se ve sin leerlo: este no se puede ni abrir, y aun así se dice que es muy grande.
        #[cfg(unix)]
        {
            let ruta = archivo(fuera.path(), "gigante.pdf", &justo);
            disco::solo_mio(&ruta, 0).unwrap();
            assert_eq!(codigo(agrega(&ruta)), "adjunto_grande");
        }
        assert_eq!(codigo(agrega(&fuera.path().join("no hay.pdf"))), "archivo");
        assert_eq!(codigo(agrega(fuera.path())), "archivo");
        #[cfg(unix)]
        {
            let ruta = archivo(fuera.path(), "ajeno.pdf", b"%PDF-");
            disco::solo_mio(&ruta, 0).unwrap();
            // A root nada le está prohibido.
            if File::open(&ruta).is_err() {
                assert_eq!(codigo(agrega(&ruta)), "archivo");
            }
        }
        let quedo = b.adjuntos(&e).unwrap();
        assert_eq!(nombres(&quedo), ["justo.pdf"]);
        justo.pop();
        assert!(*b.abrir_adjunto(&quedo[0].uid).unwrap().contenido == justo);
    }

    #[test]
    fn los_de_una_nota_firmada_y_los_de_sus_anexos_no_se_tocan_con_sql() {
        let dir = tempfile::tempdir().unwrap();
        let p = puesto(dir.path());
        let (b, [suelto, de_borrador, de_nota, de_anexo, por_anexar]) = (&p.b, &p.uids);
        let anexo = nota(&p, &p.firmada).anexos[0].uid.clone();
        let (e, firmada, borrador) = (&p.e, &p.firmada, &p.borrador);
        b.quitar_adjunto(suelto).unwrap();
        let otro_suelto = adjunta(b, Destino::Expediente(e), "otro.pdf", "otro").unwrap();
        let foto = || (b.adjuntos(e).unwrap(), b.notas(e).unwrap());
        let antes = foto();
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        let mut intentos = vec!["DELETE FROM adjunto".to_owned()];
        for fijo in [de_nota, de_anexo] {
            for cambio in [
                "contenido = x'00'",
                "meta = x'00'",
                "firma = zeroblob(64)",
                "publica = zeroblob(32)",
                "fecha = 0",
                "archivado = 1",
                "uid = 'x'",
                "nota = NULL",
                "nota = NULL, anexo = NULL",
                "anexo = 'x'",
                &format!("nota = '{borrador}', anexo = NULL"),
                "expediente = 'x'",
            ] {
                intentos.push(format!("UPDATE adjunto SET {cambio} WHERE uid = '{fijo}'"));
                intentos.push(format!("UPDATE OR REPLACE adjunto SET {cambio} WHERE uid = '{fijo}'"));
            }
            let columnas = "expediente, nota, anexo, fecha, archivado, meta, firma, publica, contenido";
            intentos.extend([
                format!("DELETE FROM adjunto WHERE uid = '{fijo}'"),
                format!("REPLACE INTO adjunto SELECT * FROM adjunto WHERE uid = '{fijo}'"),
                format!("INSERT OR REPLACE INTO adjunto SELECT NULL, '{fijo}', {columnas} FROM adjunto WHERE uid = '{de_borrador}'"),
                format!("INSERT INTO adjunto SELECT * FROM adjunto WHERE uid = '{fijo}' ON CONFLICT DO UPDATE SET fecha = 9"),
                format!("REPLACE INTO adjunto SELECT NULL, uid, {columnas} FROM adjunto WHERE uid = '{fijo}'"),
                // Por su `rowid`: que uno permitido lo desplace, o cambiárselo.
                format!("REPLACE INTO adjunto SELECT (SELECT id FROM adjunto WHERE uid = '{fijo}'), 'x', {columnas} FROM adjunto WHERE uid = '{de_borrador}'"),
                format!("UPDATE OR REPLACE adjunto SET rowid = (SELECT id FROM adjunto WHERE uid = '{fijo}') WHERE uid = '{de_borrador}'"),
                format!("UPDATE OR REPLACE adjunto SET id = (SELECT id FROM adjunto WHERE uid = '{fijo}') WHERE uid = '{suelto}'"),
                format!("UPDATE adjunto SET rowid = 99 WHERE uid = '{fijo}'"),
                format!("UPDATE adjunto SET _rowid_ = 99 WHERE uid = '{fijo}'"),
                format!("DELETE FROM adjunto WHERE rowid = (SELECT id FROM adjunto WHERE uid = '{fijo}')"),
                // Agregar otro junto a él.
                format!("INSERT INTO adjunto SELECT NULL, 'x', {columnas} FROM adjunto WHERE uid = '{fijo}'"),
                // Que otro tome su lugar.
                format!("UPDATE OR REPLACE adjunto SET uid = '{fijo}' WHERE uid = '{de_borrador}'"),
            ]);
        }
        for ajeno in [suelto, de_borrador, por_anexar] {
            intentos
                .push(format!("UPDATE adjunto SET nota = '{firmada}', anexo = NULL WHERE uid = '{ajeno}'"));
            intentos.push(format!(
                "UPDATE adjunto SET nota = '{firmada}', anexo = '{anexo}' WHERE uid = '{ajeno}'"
            ));
        }
        // El suelto se archiva una vez, y no se borra.
        intentos.push(format!("UPDATE adjunto SET archivado = NULL WHERE uid = '{suelto}'"));
        intentos.push(format!("UPDATE adjunto SET archivado = 1 WHERE uid = '{suelto}'"));
        intentos.push(format!("DELETE FROM adjunto WHERE uid = '{otro_suelto}'"));
        for sql in &intentos {
            let error = b.con.execute(sql, []).err().and_then(|e| e.sqlite_extended_error_code());
            assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
            assert!(foto() == antes, "{sql}");
        }
        assert_eq!(dice(b, de_nota).unwrap(), "de nota");
        assert_eq!(dice(b, de_anexo).unwrap(), "de anexo");
    }

    #[test]
    fn sin_los_candados_las_firmas_delatan_cualquier_cambio() {
        let dir = tempfile::tempdir().unwrap();
        let p = puesto(dir.path());
        let (b, [suelto, _, de_nota, de_anexo, _]) = (&p.b, &p.uids);
        sin_candados(b);
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        // La firma de la nota, y si el adjunto se entrega.
        let con = |adjunto: &str, sql: &str| {
            b.con.execute_batch("SAVEPOINT prueba").unwrap();
            assert!(b.con.execute(sql, []).unwrap() > 0, "{sql}");
            let firma = nota(&p, &p.firmada).firmada.unwrap().1;
            let entrega = codigo(b.abrir_adjunto(adjunto).map(drop));
            b.con.execute_batch("ROLLBACK TO prueba; RELEASE prueba").unwrap();
            (firma, entrega)
        };
        let columnas = "fecha, archivado, meta, firma, publica, contenido";
        let (nota, si, no) = (&p.firmada, Firma::Verifica, Firma::NoVerifica);
        // Agregar, quitar, mover, o cambiar la firma de uno.
        let copia = format!(
            "INSERT INTO adjunto SELECT NULL, '{}', expediente, '{nota}', NULL, {columnas} FROM adjunto WHERE uid = '{suelto}'",
            crate::llaves::uid()
        );
        assert_eq!(con(de_nota, &copia), (no, ""));
        assert_eq!(con(de_nota, &format!("DELETE FROM adjunto WHERE uid = '{de_nota}'")), (no, "no_esta"));
        assert_eq!(con(de_nota, "DELETE FROM adjunto WHERE anexo IS NULL"), (no, "no_esta"), "ni como v1");
        for (cambio, entrega) in [
            ("nota = NULL".to_owned(), "adjunto_firma"),
            (format!("nota = '{}'", p.borrador), "adjunto_firma"),
            ("anexo = lower(uid)".to_owned(), "adjunto_firma"),
            ("firma = zeroblob(64)".to_owned(), "adjunto_firma"),
            ("firma = x'00'".to_owned(), "adjunto_firma"),
            (format!("uid = '{}'", crate::llaves::uid()), "no_esta"),
        ] {
            let sql = format!("UPDATE adjunto SET {cambio} WHERE uid = '{de_nota}'");
            assert_eq!(con(de_nota, &sql), (no, entrega), "{cambio}");
        }
        // Cambiar lo que trae rompe su propia firma, que es lo que cubre la de la nota.
        for uid in [de_nota, de_anexo, suelto] {
            for cambio in [
                "contenido = x'00'",
                "meta = x'00'",
                "publica = zeroblob(32)",
                "(meta, contenido) = (contenido, meta)",
            ] {
                let sql = format!("UPDATE adjunto SET {cambio} WHERE uid = '{uid}'");
                assert_eq!(con(uid, &sql), (si, "adjunto_firma"), "{cambio}");
            }
            let otro = format!(
                "UPDATE adjunto SET ({columnas}) = (SELECT {columnas} FROM adjunto WHERE uid = '{}') WHERE uid = '{uid}'",
                p.uids[1]
            );
            assert_eq!(con(uid, &otro), (if uid == de_nota { no } else { si }, "adjunto_firma"));
        }
        // El orden en la base no cuenta: la firma los ordena, como en Monali.
        let orden = "UPDATE adjunto SET fecha = -fecha";
        assert_eq!(con(de_nota, orden), (si, ""));
        // Lo que ninguna firma cubre, tampoco en Monali: la fecha, el archivado y cuáles son los de un anexo.
        assert_eq!(con(de_nota, &format!("DELETE FROM adjunto WHERE uid = '{de_anexo}'")), (si, ""));
    }

    #[test]
    fn un_disco_lleno_no_deja_un_adjunto_a_medias() {
        let dir = tempfile::tempdir().unwrap();
        let p = puesto(dir.path());
        let (b, antes) = (&p.b, p.b.adjuntos(&p.e).unwrap());
        let paginas: i64 = b.con.query_row("PRAGMA page_count", [], |f| f.get(0)).unwrap();
        let limite =
            |n: i64| b.con.query_row(&format!("PRAGMA max_page_count = {n}"), [], |_| Ok(())).unwrap();
        limite(paginas + 50);
        let grande = "x".repeat(1 << 20);
        assert_eq!(codigo(adjunta(b, Destino::Expediente(&p.e), "g.pdf", &grande)), "base");
        assert_eq!(b.adjuntos(&p.e).unwrap(), antes);
        limite(1 << 30);
        let uid = adjunta(b, Destino::Expediente(&p.e), "g.pdf", &grande).unwrap();
        assert!(dice(b, &uid).unwrap() == grande);
        assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Integra(_)));
    }

    /// Lo que corre el proceso que se va a matar con uno de 10 MB a medio guardar. Suelto no hace nada.
    #[test]
    fn hijo_que_agrega_y_espera() {
        let Some(dir) = std::env::var_os("MONALI_PRUEBA_HIJO") else { return };
        let b = abre(dir.as_ref(), CLAVE).unwrap();
        let e = b.ver_paciente(&b.pacientes().unwrap()[0].uid).unwrap().remove(0).uid;
        adjunta(&b, Destino::Expediente(&e), "completo.pdf", "completo").unwrap();
        en_cada_paso(
            move |paso| if paso == "adjuntar: sin confirmar" { listo(dir.as_ref()) } else { Ok(()) },
            || adjunta(&b, Destino::Expediente(&e), "a medias.pdf", &"x".repeat(9 << 20)).unwrap(),
        );
    }

    #[test]
    fn matar_el_programa_mientras_agrega_uno_no_lo_deja_a_medias() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        drop(b);
        matar_a_medias("adjuntos::tests::hijo_que_agrega_y_espera", dir.path());
        let wal = fs::metadata(dir.path().join("expedientes.sqlite3-wal")).unwrap().len();
        assert!(wal > 1 << 20, "una parte ya estaba en el disco");
        let b = abre(dir.path(), CLAVE).unwrap();
        let quedo = b.adjuntos(&e).unwrap();
        assert_eq!(nombres(&quedo), ["completo.pdf"]);
        assert_eq!(dice(&b, &quedo[0].uid).unwrap(), "completo");
        assert_eq!(nota_de(&b, &p.uid), NOTA);
        assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Integra(_)));
        nada_legible(dir.path());
    }

    #[test]
    fn una_copia_que_falla_no_deja_nada_a_medias() {
        let (dir, fuera) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let p = puesto(dir.path());
        let abierto = p.b.abrir_adjunto(&p.uids[0]).unwrap();
        assert_eq!(abierto.nombre, "suelto.pdf");
        let ruta = archivo(fuera.path(), "suelto.pdf", b"lo de antes");
        let hay = || fs::read_dir(fuera.path()).unwrap().count();
        for falla in ["entregar: escrito", "entregar: archivo aparte"] {
            let gancho = move |paso| match paso {
                _ if paso == falla => Err(Error::Archivo(ErrorKind::StorageFull.into())),
                _ => Ok(()),
            };
            assert_eq!(codigo(en_cada_paso(gancho, || p.b.descargar(&abierto, &ruta))), "archivo");
            assert_eq!((fs::read(&ruta).unwrap(), hay()), (b"lo de antes".to_vec(), 1));
        }
        assert_eq!(codigo(p.b.descargar(&abierto, &fuera.path().join("no hay/x.pdf"))), "archivo");
        p.b.descargar(&abierto, &ruta).unwrap();
        assert_eq!((fs::read(&ruta).unwrap(), hay()), (b"%PDF-1.7 suelto".to_vec(), 1));
    }

    /// Cuánto tarda un expediente de 200 MB. Es lenta: `cargo test --release -p monali-nucleo --lib -- --ignored
    /// --nocapture doscientos`.
    #[test]
    #[ignore = "mide tiempos: tarda cerca de un minuto"]
    fn doscientos_megas_de_adjuntos() {
        let (dir, usb, fuera) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let mut datos = vec![b'x'; MAXIMO as usize];
        datos[..5].copy_from_slice(b"%PDF-");
        let ruta = archivo(fuera.path(), "grande.pdf", &datos);
        let agregar: Vec<_> = (0..20)
            .map(|_| {
                let antes = Instant::now();
                b.adjuntar(Destino::Expediente(&e), &ruta).unwrap();
                antes.elapsed()
            })
            .collect();
        println!("agregar 10 MB: {:?} a {:?}", agregar.iter().min().unwrap(), agregar.iter().max().unwrap());
        drop(b);
        let antes = Instant::now();
        let b = abre(dir.path(), CLAVE).unwrap();
        println!("abrir la bóveda: {:?}", antes.elapsed());
        let antes = Instant::now();
        let lista = b.adjuntos(&e).unwrap();
        let abrir = antes.elapsed();
        println!("abrir la lista: {abrir:?}");
        let antes = Instant::now();
        b.notas(&e).unwrap();
        println!("abrir las notas: {:?}", antes.elapsed());
        let antes = Instant::now();
        let uno = b.abrir_adjunto(&lista[0].uid).unwrap();
        b.descargar(&uno, &fuera.path().join("copia.pdf")).unwrap();
        println!("descargar 10 MB: {:?}", antes.elapsed());
        let antes = Instant::now();
        b.quitar_adjunto(&lista[0].uid).unwrap();
        println!("archivar: {:?}", antes.elapsed());
        let antes = Instant::now();
        crate::respaldo::crear(&b, usb.path(), 3).unwrap();
        println!("respaldar: {:?}", antes.elapsed());
        assert!(lista.len() == 20 && abrir.as_millis() < 50, "sin leer lo que traen");
    }
}
