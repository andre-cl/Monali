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
use crate::{Error, Resultado};

/// Recibe la llave de la bóveda, por si tiene que abrir sobres. La tabla `cuenta` se lee antes de migrar:
/// quien la cambie debe seguir leyendo las versiones anteriores.
pub(crate) type Migracion = fn(&Transaction<'_>, &Llave) -> Resultado<()>;

pub(crate) const MIGRACIONES: &[Migracion] = &[|tx, _| Ok(tx.execute_batch(include_str!("esquema/v1.sql"))?)];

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

    use super::*;
    use crate::base::{Boveda, Entrada};
    use crate::pruebas::{
        BARATO, CLAVE, INICIO, KIT, NOTA, abre, archivos, crear, llena, mudo, nada_legible, perfil,
    };

    fn muestra(version: usize) -> PathBuf {
        format!("{}/tests/muestras/base-v{version}.bin", env!("CARGO_MANIFEST_DIR")).into()
    }

    fn esquema(con: &Connection) -> Vec<(String, Option<String>)> {
        let mut consulta = con.prepare("SELECT name, sql FROM sqlite_schema ORDER BY name").unwrap();
        consulta.query_map([], |f| Ok((f.get(0)?, f.get(1)?))).unwrap().collect::<Result<_, _>>().unwrap()
    }

    /// Una versión 2 inventada: rehace una tabla con relaciones y usa la llave, como lo haría una real.
    pub(crate) const FUTURA: Migracion = |tx, llave| {
        tx.execute_batch(
            "CREATE TABLE paciente2 (uid TEXT PRIMARY KEY, sobre BLOB NOT NULL, marca BLOB NOT NULL) STRICT",
        )?;
        let marca = crate::sobre::cifrar(llave, "lite:boveda", b"marca", "prueba");
        tx.execute("INSERT INTO paciente2 SELECT uid, sobre, ? FROM paciente", [marca])?;
        Ok(tx.execute_batch("DROP TABLE paciente; ALTER TABLE paciente2 RENAME TO paciente")?)
    };

    fn abrir_v2(dir: &Path, segunda: Migracion) -> Resultado<Boveda> {
        let migraciones = [MIGRACIONES[0], segunda];
        Boveda::abrir_con(dir, Entrada::Clave(CLAVE), File::create(dir.join("candado"))?, &migraciones)
    }

    #[test]
    fn la_muestra_de_cada_version_se_abre_y_llega_a_la_actual() {
        // Con MONALI_MUESTRA_BASE=1 escribe la de la versión actual (`make lite-muestras`).
        if std::env::var_os("MONALI_MUESTRA_BASE").is_some() {
            let dir = tempfile::tempdir().unwrap();
            copiar(&llena(dir.path()).0.con, &muestra(MIGRACIONES.len())).unwrap();
        }
        for version in 1..=MIGRACIONES.len() {
            let dir = tempfile::tempdir().unwrap();
            let ruta = dir.path().join("expedientes.sqlite3");
            fs::copy(muestra(version), &ruta).expect("falta la muestra: make lite-muestras");
            assert_eq!(super::version(&ruta, MIGRACIONES.len()).unwrap(), version);
            let b = abre(dir.path(), CLAVE).unwrap();
            let p = b.pacientes().unwrap().remove(0);
            assert_eq!((p.nombres.as_str(), b.nota(&p.uid).unwrap().as_str()), ("Zoraida", NOTA));
            assert_eq!(b.citas(INICIO, INICIO + 1).unwrap().len(), 1);
            assert!(b.perfil().unwrap() == perfil());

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
        let b = abrir_v2(dir.path(), FUTURA).unwrap();
        assert_eq!(b.nota(&p.uid).unwrap(), NOTA);
        let marca: Vec<u8> = b.con.query_row("SELECT marca FROM paciente", [], |f| f.get(0)).unwrap();
        assert_eq!(crate::sobre::abrir(&b.llave, &marca, "prueba").unwrap(), b"marca");
        let relaciones: bool = b.con.query_row("PRAGMA foreign_keys", [], |f| f.get(0)).unwrap();
        assert!(relaciones);
        let acciones: Vec<_> =
            b.eventos(&Default::default(), 3).unwrap().into_iter().map(|e| (e.accion, e.datos)).collect();
        assert_eq!(acciones[2], ("cuenta.migrar".to_owned(), r#"{"a":2,"de":1}"#.to_owned()));
        assert!(matches!(b.verificar_bitacora().unwrap(), crate::bitacora::Estado::Integra(_)));
        nada_legible(dir.path());
        drop(b);
        // El programa anterior ya no la abre, y la copia sigue siendo de la versión anterior.
        assert_eq!(abre(dir.path(), CLAVE).unwrap_err().codigo(), "mas_nueva");
        let copia = &copias(dir.path()).unwrap()[0];
        fs::copy(copia, dir.path().join("expedientes.sqlite3")).unwrap();
        assert_eq!(abre(dir.path(), CLAVE).unwrap().nota(&p.uid).unwrap(), NOTA);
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
            assert_eq!(abrir_v2(dir.path(), mala).unwrap_err().codigo(), codigo);
            assert_eq!(abre(dir.path(), CLAVE).unwrap().nota(&p.uid).unwrap(), NOTA);
        }
    }

    #[test]
    fn la_cabecera_dice_la_version_aunque_el_wal_siga_ahi() {
        let dir = tempfile::tempdir().unwrap();
        drop(llena(dir.path()));
        let b = abrir_v2(dir.path(), FUTURA).unwrap();
        assert_eq!(version(&dir.path().join("expedientes.sqlite3"), 2).unwrap(), 2);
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
