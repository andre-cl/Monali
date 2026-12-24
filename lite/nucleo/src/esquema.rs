//! El esquema de la base y sus versiones.
//!
//! Para agregar una: un archivo `esquema/vN.sql` (o una función, si hay que volver a cifrar algo), su
//! renglón al final de `MIGRACIONES` y la muestra de la versión anterior en `tests/muestras`. Una
//! versión publicada no se vuelve a tocar.

use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};

use rusqlite::{Connection, Transaction};

use crate::disco::{asegurar, borrar, con_final, mover, paso};
use crate::sodio::Llave;
use crate::{Error, Resultado, citas, notas, plantillas};

/// Recibe la llave de la bóveda, por si tiene que abrir sobres. La tabla `cuenta` se lee antes de migrar:
/// quien la cambie debe seguir leyendo las versiones anteriores.
pub(crate) type Migracion = fn(&Transaction<'_>, &Llave) -> Resultado<()>;

pub(crate) const MIGRACIONES: &[Migracion] = &[
    |tx, _| Ok(tx.execute_batch(include_str!("esquema/v1.sql"))?),
    |tx, llave| {
        tx.execute_batch(include_str!("esquema/v2.sql"))?;
        plantillas::sembrar(tx, llave)?;
        notas::con_plantilla(tx, llave)
    },
    |tx, llave| {
        tx.execute_batch(include_str!("esquema/v3.sql"))?;
        citas::con_tipo(tx, llave)
    },
];

/// Marca de las bases de Lite (`PRAGMA application_id`): «MnLt».
const MARCA: u32 = 0x4d6e_4c74;
const ANTES: &str = "antes-de-migrar-v";

/// La versión de una base, sin abrirla: así una que Lite no entiende queda intacta.
pub(crate) fn version(ruta: &Path, conocida: usize) -> Resultado<usize> {
    let mut cabecera = vec![];
    File::open(ruta)?.take(100).read_to_end(&mut cabecera)?;
    version_de(&cabecera, conocida)
}

/// Lo mismo, de los primeros 100 bytes del archivo.
pub(crate) fn version_de(cabecera: &[u8], conocida: usize) -> Resultado<usize> {
    let numero = |i| cabecera.get(i..i + 4).map(|b| u32::from_be_bytes([b[0], b[1], b[2], b[3]]));
    if !cabecera.starts_with(b"SQLite format 3\0") || numero(68) != Some(MARCA) {
        return Err(Error::BaseAjena);
    }
    match numero(60).unwrap_or(0) as usize {
        0 => Err(Error::BaseAjena),
        v if v > conocida => Err(Error::MasNueva),
        v => Ok(v),
    }
}

/// Aplica lo que falte desde la versión `de`, cada una en su transacción.
pub(crate) fn aplicar(
    con: &Connection,
    llave: &Llave,
    migraciones: &[Migracion],
    de: usize,
) -> Resultado<()> {
    con.pragma_update(None, "application_id", MARCA)?;
    // Rehacer una tabla con las relaciones activas borraría lo que cuelga de ella; se revisan al final.
    con.pragma_update(None, "foreign_keys", false)?;
    for (i, migracion) in migraciones.iter().enumerate().skip(de) {
        let tx = con.unchecked_transaction()?;
        migracion(&tx, llave)?;
        if tx.prepare("PRAGMA foreign_key_check")?.exists([])? {
            return Err(Error::Alterada);
        }
        tx.pragma_update(None, "user_version", (i + 1) as i64)?;
        tx.commit()?;
        paso("migrar: versión aplicada")?;
    }
    Ok(con.pragma_update(None, "foreign_keys", true)?)
}

/// Migra una base en uso. Primero deja a un lado una copia de como estaba.
pub(crate) fn migrar(
    con: &Connection,
    ruta: &Path,
    llave: &Llave,
    migraciones: &[Migracion],
    de: usize,
) -> Resultado<()> {
    let copia = ruta.with_file_name(format!("{ANTES}{de}.sqlite3"));
    copiar(con, &con_final(&copia, ".parcial"))?;
    paso("migrar: copia escrita")?;
    mover(&con_final(&copia, ".parcial"), &copia)?;
    paso("migrar: copia en su lugar")?;
    // Con WAL la versión nueva podría quedarse fuera del archivo principal, y un programa anterior no la
    // vería al leer la cabecera.
    con.execute_batch("PRAGMA journal_mode=DELETE")?;
    aplicar(con, llave, migraciones, de)?;
    con.execute_batch("PRAGMA journal_mode=WAL")?;
    paso("migrar: de vuelta en WAL")
}

/// Una copia consistente y ya en el disco, aunque la base esté en uso.
pub(crate) fn copiar(con: &Connection, a: &Path) -> Resultado<()> {
    borrar(a)?;
    let destino = a.to_str().ok_or(Error::Archivo(std::io::ErrorKind::InvalidFilename.into()))?;
    con.execute("VACUUM INTO ?", [destino])?;
    asegurar(a)
}

/// Las copias que dejó `migrar` en esta carpeta.
pub(crate) fn copias(dir: &Path) -> Resultado<Vec<PathBuf>> {
    let mut out = vec![];
    for archivo in std::fs::read_dir(dir)? {
        let archivo = archivo?;
        if archivo.file_name().to_string_lossy().starts_with(ANTES) {
            out.push(archivo.path());
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use std::fs;

    use jiff::civil::time;

    use super::*;
    use crate::base::{Boveda, Entrada};
    use crate::citas::Estado;
    use crate::horario::Regla;
    use crate::pruebas::{
        BARATO, CLAVE, INICIO, KIT, NOTA, SECCIONES, abre, archivos, con_todo, crear, llena, mudo,
        nada_legible, nota_de, perfil, revisar_agenda, revisar_notas,
    };

    fn muestra(version: usize) -> PathBuf {
        format!("{}/tests/muestras/base-v{version}.bin", env!("CARGO_MANIFEST_DIR")).into()
    }

    fn esquema(con: &Connection) -> Vec<(String, Option<String>)> {
        let mut consulta = con.prepare("SELECT name, sql FROM sqlite_schema ORDER BY name").unwrap();
        consulta.query_map([], |f| Ok((f.get(0)?, f.get(1)?))).unwrap().collect::<Result<_, _>>().unwrap()
    }

    /// Una versión 4 inventada que usa la llave.
    const FUTURA: Migracion = |tx, llave| {
        tx.execute_batch("ALTER TABLE paciente ADD COLUMN marca BLOB")?;
        let marca = crate::sobre::cifrar(llave, "lite:boveda", b"marca", "prueba");
        tx.execute("UPDATE paciente SET marca = ?", [marca])?;
        Ok(())
    };

    fn abrir_v4(dir: &Path, cuarta: Migracion) -> Resultado<Boveda> {
        let migraciones = [MIGRACIONES, &[cuarta]].concat();
        Boveda::abrir_con(dir, Entrada::Clave(CLAVE), File::create(dir.join("candado"))?, &migraciones)
    }

    #[test]
    fn la_muestra_de_cada_version_se_abre_y_llega_a_la_actual() {
        // Con MONALI_MUESTRA_BASE=1 escribe la de la versión actual (`make lite-muestras`).
        if std::env::var_os("MONALI_MUESTRA_BASE").is_some() {
            let dir = tempfile::tempdir().unwrap();
            let (b, p) = llena(dir.path());
            con_todo(&b, &p);
            copiar(&b.con, &muestra(MIGRACIONES.len())).unwrap();
        }
        for version in 1..=MIGRACIONES.len() {
            let dir = tempfile::tempdir().unwrap();
            let ruta = dir.path().join("expedientes.sqlite3");
            fs::copy(muestra(version), &ruta).expect("falta la muestra: make lite-muestras");
            assert_eq!(super::version(&ruta, MIGRACIONES.len()).unwrap(), version);
            let b = abre(dir.path(), CLAVE).unwrap();
            let p = b.pacientes().unwrap().remove(0);
            assert_eq!((p.nombres.as_str(), nota_de(&b, &p.uid).as_str()), ("Zoraida", NOTA));
            assert_eq!(b.citas(INICIO, INICIO + 1).unwrap().len(), 1);
            assert!(b.perfil().unwrap() == perfil());
            // Las fechas que la versión 1 no guardaba salen de la bitácora.
            let expediente = &b.ver_paciente(&p.uid).unwrap()[0];
            assert!(p.alta > 1_700_000_000_000 && expediente.creado >= p.alta);
            assert_eq!(expediente.pacientes, std::slice::from_ref(&p.uid));
            // La nota sin plantilla de la versión 1 queda en la narrativa, como borrador, con su fecha.
            let notas = b.notas(&expediente.uid).unwrap();
            let sin_firmar = notas.iter().find(|n| n.firmada.is_none()).unwrap();
            let narrativa = b.plantilla(&sin_firmar.plantilla, sin_firmar.version).unwrap();
            assert_eq!(
                (narrativa.plantilla.clave.as_str(), sin_firmar.creada >= p.alta),
                ("narrativa", true)
            );
            let cuantas = version.min(2);
            assert_eq!((notas.len(), expediente.notas), (cuantas, cuantas as i64));
            if version > 1 {
                let (_, secciones) = b.ver_expediente(&expediente.uid).unwrap();
                assert!(secciones.values().map(|v| v.contenido.texto.as_str()).eq(SECCIONES));
                assert_eq!(b.pacientes().unwrap().len(), 2, "el bloqueado no sale");
                assert_eq!(b.cie10().unwrap().total(), 1);
                revisar_notas(&b, &expediente.uid);
            }
            if version > 2 {
                revisar_agenda(&b);
            }

            // Quien cambie una versión ya publicada tendría bases con dos esquemas distintos.
            let nueva = tempfile::tempdir().unwrap();
            assert_eq!(esquema(&b.con), esquema(&crear(nueva.path()).unwrap().con));
            drop(b);
            assert_eq!(super::version(&ruta, MIGRACIONES.len()).unwrap(), MIGRACIONES.len());
        }
    }

    #[test]
    fn migrar_conserva_todo_y_deja_una_copia_de_antes() {
        let dir = tempfile::tempdir().unwrap();
        let p = llena(dir.path()).1;
        let b = abrir_v4(dir.path(), FUTURA).unwrap();
        assert_eq!(nota_de(&b, &p.uid), NOTA);
        let marca: Vec<u8> = b.con.query_row("SELECT marca FROM paciente", [], |f| f.get(0)).unwrap();
        assert_eq!(crate::sobre::abrir(&b.llave, &marca, "prueba").unwrap(), b"marca");
        let relaciones: bool = b.con.query_row("PRAGMA foreign_keys", [], |f| f.get(0)).unwrap();
        assert!(relaciones);
        let acciones: Vec<_> =
            b.eventos(&Default::default(), 4).unwrap().into_iter().map(|e| (e.accion, e.datos)).collect();
        assert_eq!(acciones[3], ("cuenta.migrar".to_owned(), r#"{"a":4,"de":3}"#.to_owned()));
        assert!(matches!(b.verificar_bitacora().unwrap(), crate::bitacora::Estado::Integra(_)));
        nada_legible(dir.path());
        drop(b);
        // El programa anterior ya no la abre, y la copia sigue siendo de la versión anterior.
        assert_eq!(abre(dir.path(), CLAVE).unwrap_err().codigo(), "mas_nueva");
        let copia = &copias(dir.path()).unwrap()[0];
        fs::copy(copia, dir.path().join("expedientes.sqlite3")).unwrap();
        assert_eq!(nota_de(&abre(dir.path(), CLAVE).unwrap(), &p.uid), NOTA);
        assert!(!archivos(dir.path()).iter().any(|(n, _)| n.ends_with(".parcial")));
    }

    #[test]
    fn una_migracion_que_falla_no_cambia_nada() {
        let dir = tempfile::tempdir().unwrap();
        let p = llena(dir.path()).1;
        let casos: [(Migracion, &str); 2] = [
            (|tx, _| Ok(tx.execute_batch("CREATE TABLE otra (a); SELECT no_existe()")?), "base"),
            (|tx, _| Ok(tx.execute_batch("DELETE FROM paciente")?), "alterada"),
        ];
        for (mala, codigo) in casos {
            assert_eq!(abrir_v4(dir.path(), mala).unwrap_err().codigo(), codigo);
            assert_eq!(nota_de(&abre(dir.path(), CLAVE).unwrap(), &p.uid), NOTA);
        }
    }

    /// Todas las filas de todas las tablas.
    fn contenido(con: &Connection) -> Vec<(String, Vec<Vec<rusqlite::types::Value>>)> {
        let mut consulta =
            con.prepare("SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name").unwrap();
        let tablas =
            consulta.query_map([], |f| f.get(0)).unwrap().collect::<Result<Vec<String>, _>>().unwrap();
        let filas = |tabla: &str| {
            let mut consulta = con.prepare(&format!("SELECT * FROM {tabla}")).unwrap();
            let n = consulta.column_count();
            let filas = consulta.query_map([], |f| (0..n).map(|i| f.get(i)).collect()).unwrap();
            filas.collect::<Result<_, _>>().unwrap()
        };
        tablas.into_iter().map(|t| (t.clone(), filas(&t))).collect()
    }

    /// Si una nota de la versión 1 no puede pasar a la 2, la base se queda en la 1, idéntica.
    #[test]
    fn una_nota_que_no_se_puede_migrar_deja_la_base_como_estaba() {
        // Un candado que no deja escribir la nota nueva: la migración falla a la mitad.
        let sin_escribir: Migracion = |tx, llave| {
            tx.execute_batch(include_str!("esquema/v2.sql"))?;
            plantillas::sembrar(tx, llave)?;
            tx.execute_batch(
                "CREATE TRIGGER no_cabe BEFORE INSERT ON nota BEGIN SELECT RAISE(ABORT, 'no'); END",
            )?;
            notas::con_plantilla(tx, llave)
        };
        let casos: [(&str, Migracion, &str); 2] =
            [("DELETE FROM llave_expediente", MIGRACIONES[1], "alterada"), ("", sin_escribir, "base")];
        for (dano, segunda, codigo) in casos {
            let dir = tempfile::tempdir().unwrap();
            let ruta = dir.path().join("expedientes.sqlite3");
            fs::copy(muestra(1), &ruta).unwrap();
            let con = Connection::open(&ruta).unwrap();
            con.execute_batch(dano).unwrap();
            let antes = (esquema(&con), contenido(&con));
            drop(con);
            for _ in 0..2 {
                let candado = File::create(dir.path().join("candado")).unwrap();
                let migraciones = [MIGRACIONES[0], segunda];
                let error =
                    Boveda::abrir_con(dir.path(), Entrada::Clave(CLAVE), candado, &migraciones).unwrap_err();
                assert_eq!(error.codigo(), codigo);
                // Lo que mira el programa anterior: la versión en la cabecera, el esquema y las filas.
                assert_eq!(version(&ruta, 1).unwrap(), 1);
                let con = Connection::open(&ruta).unwrap();
                assert!((esquema(&con), contenido(&con)) == antes, "{codigo}: la base cambió");
                let sana: String = con.query_row("PRAGMA integrity_check", [], |f| f.get(0)).unwrap();
                assert_eq!(sana, "ok");
            }
            // Si lo que falló fue el programa y no la base, uno corregido la migra completa.
            if dano.is_empty() {
                let b = abre(dir.path(), CLAVE).unwrap();
                assert_eq!(nota_de(&b, &b.pacientes().unwrap()[0].uid), NOTA);
            }
        }
    }

    /// Las citas de la versión 2 pasan todas, también las que ya se encimaban, y a la hora que tenían.
    #[test]
    fn las_citas_de_antes_se_conservan_aunque_se_encimen() {
        let dir = tempfile::tempdir().unwrap();
        let ruta = dir.path().join("expedientes.sqlite3");
        fs::copy(muestra(2), &ruta).unwrap();
        let con = Connection::open(&ruta).unwrap();
        // Junto a la que ya hay: una encimada, una a la misma hora y la de alguien bloqueado.
        con.execute_batch(&format!(
            "INSERT INTO cita SELECT 'encimada', paciente, inicio + 600, fin + 900 FROM cita;
             INSERT INTO cita SELECT 'igual', paciente, {INICIO}, {INICIO} + 60 FROM cita LIMIT 1;
             INSERT INTO cita SELECT 'oculta', uid, 5, 65 FROM paciente WHERE bloqueado IS NOT NULL;"
        ))
        .unwrap();
        let citas = |con: &Connection| -> Vec<(String, String, i64, i64)> {
            let mut consulta =
                con.prepare("SELECT uid, paciente, inicio, fin FROM cita ORDER BY uid").unwrap();
            let filas = consulta.query_map([], |f| Ok((f.get(0)?, f.get(1)?, f.get(2)?, f.get(3)?))).unwrap();
            filas.collect::<Result<_, _>>().unwrap()
        };
        let antes = citas(&con);
        assert_eq!(antes.len(), 4);
        drop(con);
        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(citas(&b.con), antes);
        let tipos = b.tipos().unwrap();
        assert_eq!((tipos.len(), tipos[0].nombre.as_str(), tipos[0].precio), (1, "Sesión", 0));
        let vistas = b.citas(0, i64::MAX).unwrap();
        assert_eq!(vistas.len(), 3, "la del bloqueado sigue sin verse");
        for c in &vistas {
            assert_eq!((c.estado, &c.tipo, &c.sala), (Estado::Solicitada, &tipos[0].uid, &None));
        }
        // Encimada no se confirma; se cancela o se mueve.
        b.guardar_horario(&crate::horario::Horario {
            reglas: (0..7)
                .map(|dia| Regla { dia, desde: time(0, 0, 0, 0), hasta: time(23, 59, 0, 0) })
                .collect(),
            ..Default::default()
        })
        .unwrap();
        assert_eq!(b.marcar("encimada", Estado::Confirmada).unwrap_err().codigo(), "terapeuta");
        b.marcar("igual", Estado::Cancelada).unwrap();
        b.reagendar("encimada", crate::pruebas::lunes(0, 10, 0), None).unwrap();
        b.marcar(&vistas.iter().find(|c| c.uid.len() > 30).unwrap().uid, Estado::Confirmada).unwrap();
        drop(b);
        nada_legible(dir.path());

        // Sin citas no aparece un tipo que nadie pidió.
        let b = tempfile::tempdir().unwrap();
        assert!(crear(b.path()).unwrap().tipos().unwrap().is_empty());
    }

    #[test]
    fn la_cabecera_dice_la_version_aunque_el_wal_siga_ahi() {
        let dir = tempfile::tempdir().unwrap();
        drop(llena(dir.path()));
        let b = abrir_v4(dir.path(), FUTURA).unwrap();
        assert_eq!(version(&dir.path().join("expedientes.sqlite3"), 4).unwrap(), 4);
        drop(b);
    }

    #[test]
    fn una_ruta_que_sqlite_no_entiende_es_un_error() {
        let dir = tempfile::tempdir().unwrap();
        let b = Boveda::crear_con(dir.path(), CLAVE, &KIT, &perfil(), &mudo(), BARATO, MIGRACIONES).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::ffi::OsStrExt;
            let rara = dir.path().join(std::ffi::OsStr::from_bytes(&[0xff]));
            assert_eq!(copiar(&b.con, &rara).unwrap_err().codigo(), "archivo");
        }
        assert_eq!(copiar(&b.con, &dir.path().join("no/hay")).unwrap_err().codigo(), "base");
    }
}
