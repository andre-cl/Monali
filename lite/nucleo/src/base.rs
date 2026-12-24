//! La base local. Nombres y texto clínico van en sobres; solo quedan legibles identificadores y horarios.
//!
//! shortcut: esquema del prototipo (fase 0), con una sola llave de datos y sin migraciones. La fase 2
//! lo cambia por la jerarquía de llaves de Monali; hasta entonces, solo datos sintéticos.

use std::fs::{self, File, TryLockError};
use std::path::{Path, PathBuf};

use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use zeroize::Zeroizing;

use crate::llaves::{self, COSTO, Costo};
use crate::sodio::Llave;
use crate::{Error, Resultado, sobre};

const ARCHIVO: &str = "monali-lite.sqlite3";
const CLAVE_MINIMA: usize = 12; // la misma que Monali
const LLAVE_DATOS: &str = "lite:datos";

const ESQUEMA: &str = "
CREATE TABLE cuenta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  sal BLOB NOT NULL, ops INTEGER NOT NULL, mem INTEGER NOT NULL, llave BLOB NOT NULL
) STRICT;
CREATE TABLE paciente (uid TEXT PRIMARY KEY, sobre BLOB NOT NULL) STRICT;
CREATE TABLE nota (
  uid TEXT PRIMARY KEY, paciente TEXT NOT NULL UNIQUE REFERENCES paciente (uid), sobre BLOB NOT NULL
) STRICT;
CREATE TABLE cita (
  uid TEXT PRIMARY KEY, paciente TEXT NOT NULL REFERENCES paciente (uid),
  inicio INTEGER NOT NULL, fin INTEGER NOT NULL, CHECK (fin > inicio)
) STRICT;
CREATE INDEX cita_inicio ON cita (inicio);
";

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Paciente {
    #[serde(skip)]
    pub uid: String,
    pub nombres: String,
    pub apellidos: String,
    pub telefono: String,
}

impl Paciente {
    pub fn nombre(&self) -> String {
        format!("{} {}", self.nombres, self.apellidos)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Cita {
    pub paciente: String,
    pub inicio: i64,
    pub fin: i64,
}

/// La base abierta. Al soltarla se borra la llave de la memoria y se libera el candado.
pub struct Boveda {
    con: Connection,
    llave: Zeroizing<Llave>,
    _candado: File,
}

impl std::fmt::Debug for Boveda {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("Boveda") // nunca la llave
    }
}

/// La carpeta de datos de este sistema; `MONALI_LITE_DIR` la cambia (pruebas y desarrollo).
pub fn carpeta() -> Option<PathBuf> {
    let var = |nombre: &str| std::env::var_os(nombre).filter(|v| !v.is_empty()).map(PathBuf::from);
    if let Some(dir) = var("MONALI_LITE_DIR") {
        return Some(dir);
    }
    let base = if cfg!(windows) {
        var("LOCALAPPDATA")
    } else if cfg!(target_os = "macos") {
        var("HOME").map(|h| h.join("Library/Application Support"))
    } else {
        var("XDG_DATA_HOME").or_else(|| var("HOME").map(|h| h.join(".local/share")))
    };
    base.map(|b| b.join("monali-lite"))
}

pub fn existe(dir: &Path) -> bool {
    dir.join(ARCHIVO).exists()
}

fn candado(dir: &Path) -> Resultado<File> {
    let archivo = File::create(dir.join("candado"))?;
    match archivo.try_lock() {
        Ok(()) => Ok(archivo),
        Err(TryLockError::WouldBlock) => Err(Error::EnUso),
        Err(TryLockError::Error(e)) => Err(e.into()),
    }
}

fn conectar(ruta: &Path) -> Resultado<Connection> {
    let con = Connection::open(ruta)?;
    // Los mismos PRAGMA que backend/config/env.py; secure_delete borra de verdad lo suprimido.
    con.execute_batch(
        "PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000; PRAGMA secure_delete=ON;",
    )?;
    Ok(con)
}

#[cfg(unix)]
fn solo_mio(ruta: &Path, modo: u32) -> Resultado<()> {
    use std::os::unix::fs::PermissionsExt;
    Ok(fs::set_permissions(ruta, fs::Permissions::from_mode(modo))?)
}

#[cfg(not(unix))]
fn solo_mio(_: &Path, _: u32) -> Resultado<()> {
    Ok(()) // en Windows, %LOCALAPPDATA% ya es solo de la persona
}

impl Boveda {
    pub fn crear(dir: &Path, clave: &str) -> Resultado<Self> {
        Self::crear_con(dir, clave, COSTO)
    }

    pub(crate) fn crear_con(dir: &Path, clave: &str, costo: Costo) -> Resultado<Self> {
        if clave.chars().count() < CLAVE_MINIMA {
            return Err(Error::ClaveCorta);
        }
        fs::create_dir_all(dir)?;
        solo_mio(dir, 0o700)?;
        let candado = candado(dir)?;
        if existe(dir) {
            return Err(Error::YaExiste);
        }
        let (llave, sal) = (llaves::nueva(), llaves::sal());
        let envuelta = sobre::cifrar(&*llaves::de_clave(clave, &sal, costo)?, "wrap", &*llave, LLAVE_DATOS);
        // Se arma con otro nombre: un apagón a la mitad no deja una base sin cuenta.
        let nueva = dir.join("nueva.sqlite3");
        if nueva.exists() {
            fs::remove_file(&nueva)?;
        }
        let con = Connection::open(&nueva)?;
        solo_mio(&nueva, 0o600)?;
        con.execute_batch(ESQUEMA)?;
        con.execute(
            "INSERT INTO cuenta VALUES (1, ?, ?, ?, ?)",
            params![sal, costo.ops, costo.mem, envuelta],
        )?;
        con.close().map_err(|(_, e)| e)?;
        let ruta = dir.join(ARCHIVO);
        fs::rename(&nueva, &ruta)?;
        Ok(Self { con: conectar(&ruta)?, llave, _candado: candado })
    }

    pub fn abrir(dir: &Path, clave: &str) -> Resultado<Self> {
        if !existe(dir) {
            return Err(Error::SinCuenta); // sin esto, SQLite crearía una base vacía
        }
        let candado = candado(dir)?;
        let con = conectar(&dir.join(ARCHIVO))?;
        let (sal, costo, envuelta) = con
            .query_row("SELECT sal, ops, mem, llave FROM cuenta", [], |f| {
                Ok((f.get(0)?, Costo { ops: f.get(1)?, mem: f.get(2)? }, f.get::<_, Vec<u8>>(3)?))
            })
            .optional()?
            .ok_or(Error::SinCuenta)?;
        let claro =
            Zeroizing::new(sobre::abrir(&*llaves::de_clave(clave, &sal, costo)?, &envuelta, LLAVE_DATOS)?);
        let llave = Llave::try_from(claro.as_slice()).map_err(|_| Error::Cripto("formato"))?;
        Ok(Self { con, llave: Zeroizing::new(llave), _candado: candado })
    }

    fn cifrar(&self, claro: &[u8], contexto: &str) -> Vec<u8> {
        sobre::cifrar(&self.llave, LLAVE_DATOS, claro, contexto)
    }

    pub fn guardar_paciente(&self, p: &Paciente) -> Resultado<()> {
        let json = Zeroizing::new(serde_json::to_vec(p).map_err(|_| Error::Cripto("formato"))?);
        self.con.execute(
            "INSERT INTO paciente VALUES (?1, ?2) ON CONFLICT (uid) DO UPDATE SET sobre = ?2",
            params![p.uid, self.cifrar(&json, &format!("lite:paciente:{}", p.uid))],
        )?;
        Ok(())
    }

    /// Todos, por apellido. Se abren en memoria: la búsqueda por nombre no puede hacerse en SQL.
    pub fn pacientes(&self) -> Resultado<Vec<Paciente>> {
        let mut consulta = self.con.prepare("SELECT uid, sobre FROM paciente")?;
        let filas = consulta.query_map([], |f| Ok((f.get::<_, String>(0)?, f.get::<_, Vec<u8>>(1)?)))?;
        let mut out = vec![];
        for fila in filas {
            let (uid, dato) = fila?;
            let claro = Zeroizing::new(sobre::abrir(&self.llave, &dato, &format!("lite:paciente:{uid}"))?);
            let p: Paciente = serde_json::from_slice(&claro).map_err(|_| Error::Cripto("formato"))?;
            out.push(Paciente { uid, ..p });
        }
        out.sort_by_cached_key(|p| simple(&format!("{} {}", p.apellidos, p.nombres)));
        Ok(out)
    }

    pub fn guardar_nota(&self, paciente: &str, texto: &str) -> Resultado<()> {
        self.con.execute(
            "INSERT INTO nota VALUES (?1, ?2, ?3) ON CONFLICT (paciente) DO UPDATE SET sobre = ?3",
            params![llaves::uid(), paciente, self.cifrar(texto.as_bytes(), &format!("lite:nota:{paciente}"))],
        )?;
        Ok(())
    }

    pub fn nota(&self, paciente: &str) -> Resultado<String> {
        let dato: Option<Vec<u8>> = self
            .con
            .query_row("SELECT sobre FROM nota WHERE paciente = ?", [paciente], |f| f.get(0))
            .optional()?;
        let Some(dato) = dato else { return Ok(String::new()) };
        let claro = sobre::abrir(&self.llave, &dato, &format!("lite:nota:{paciente}"))?;
        String::from_utf8(claro).map_err(|_| Error::Cripto("formato"))
    }

    pub fn agendar(&self, c: &Cita) -> Resultado<()> {
        self.con.execute(
            "INSERT INTO cita VALUES (?, ?, ?, ?)",
            params![llaves::uid(), c.paciente, c.inicio, c.fin],
        )?;
        Ok(())
    }

    /// Citas que empiezan en `[desde, hasta)`.
    pub fn citas(&self, desde: i64, hasta: i64) -> Resultado<Vec<Cita>> {
        let mut consulta = self.con.prepare(
            "SELECT paciente, inicio, fin FROM cita WHERE inicio >= ? AND inicio < ? ORDER BY inicio",
        )?;
        let filas = consulta.query_map([desde, hasta], |f| {
            Ok(Cita { paciente: f.get(0)?, inicio: f.get(1)?, fin: f.get(2)? })
        })?;
        Ok(filas.collect::<Result<_, _>>()?)
    }

    /// Todo o nada.
    pub fn juntos<T>(&self, trabajo: impl FnOnce() -> Resultado<T>) -> Resultado<T> {
        let tx = self.con.unchecked_transaction()?;
        let valor = trabajo()?;
        tx.commit()?;
        Ok(valor)
    }
}

/// Minúsculas y sin acentos, para ordenar y buscar: «Núñez» se encuentra con «nunez».
pub fn simple(texto: &str) -> String {
    use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};
    texto.nfd().filter(|c| !is_combining_mark(*c)).collect::<String>().to_lowercase()
}

#[cfg(test)]
mod tests {
    use super::*;

    const CLAVE: &str = "contraseña sintética";
    const BARATO: Costo = Costo { ops: 1, mem: 8192 };

    fn paciente() -> Paciente {
        Paciente {
            uid: llaves::uid(),
            nombres: "Zoraida".into(),
            apellidos: "Ñúñez Prueba".into(),
            telefono: "5512345678".into(),
        }
    }

    #[test]
    fn guarda_cierra_y_vuelve_a_abrir() {
        let dir = tempfile::tempdir().unwrap();
        let (p, texto) = (paciente(), "Duró **50** minutos: pingüino, acción, 😀");
        {
            let b = Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap();
            b.guardar_paciente(&p).unwrap();
            b.guardar_nota(&p.uid, "borrador").unwrap();
            b.guardar_nota(&p.uid, texto).unwrap();
            b.agendar(&Cita { paciente: p.uid.clone(), inicio: 100, fin: 200 }).unwrap();
        }
        let b = Boveda::abrir(dir.path(), CLAVE).unwrap();
        assert_eq!(b.pacientes().unwrap(), std::slice::from_ref(&p));
        assert_eq!(b.nota(&p.uid).unwrap(), texto);
        assert_eq!((b.citas(100, 101).unwrap().len(), b.citas(0, 100).unwrap().len()), (1, 0));
    }

    #[test]
    fn otra_clave_no_abre_y_sin_cuenta_no_crea_nada() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(Boveda::abrir(dir.path(), CLAVE).unwrap_err().codigo(), "sin_cuenta");
        assert!(!existe(dir.path()));
        assert_eq!(Boveda::crear_con(dir.path(), "corta", BARATO).unwrap_err().codigo(), "clave_corta");
        drop(Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap());
        assert_eq!(Boveda::abrir(dir.path(), "otra contraseña").unwrap_err().codigo(), "autenticacion");
        assert_eq!(Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap_err().codigo(), "ya_existe");
    }

    #[test]
    fn dos_copias_a_la_vez_no() {
        let dir = tempfile::tempdir().unwrap();
        let b = Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap();
        assert_eq!(Boveda::abrir(dir.path(), CLAVE).unwrap_err().codigo(), "en_uso");
        drop(b);
        Boveda::abrir(dir.path(), CLAVE).unwrap();
    }

    #[test]
    fn en_el_disco_no_queda_nada_legible() {
        let dir = tempfile::tempdir().unwrap();
        let b = Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap();
        let p = paciente();
        b.guardar_paciente(&p).unwrap();
        b.guardar_nota(&p.uid, "Refiere insomnio").unwrap();
        let mut leidos = 0;
        for archivo in fs::read_dir(dir.path()).unwrap() {
            let ruta = archivo.unwrap().path();
            // Windows no deja leerlos mientras están bloqueados: uno va vacío y el otro es el índice del WAL.
            if cfg!(windows) && (ruta.ends_with("candado") || ruta.to_string_lossy().ends_with("-shm")) {
                continue;
            }
            let bytes = fs::read(ruta).unwrap(); // también el WAL
            leidos += bytes.len();
            for secreto in [&p.nombres, &p.apellidos, &p.telefono, "insomnio", CLAVE] {
                assert!(!bytes.windows(secreto.len()).any(|v| v == secreto.as_bytes()), "{secreto}");
            }
        }
        assert!(leidos > 4096);
    }

    #[test]
    fn un_sobre_movido_a_otro_paciente_no_abre() {
        let dir = tempfile::tempdir().unwrap();
        let b = Boveda::crear_con(dir.path(), CLAVE, BARATO).unwrap();
        let (uno, dos) = (paciente(), paciente());
        for p in [&uno, &dos] {
            b.guardar_paciente(p).unwrap();
            b.guardar_nota(&p.uid, &p.uid).unwrap();
        }
        b.con
            .execute(
                "UPDATE nota SET sobre = (SELECT sobre FROM nota WHERE paciente = ?) WHERE paciente = ?",
                [&uno.uid, &dos.uid],
            )
            .unwrap();
        assert_eq!(b.nota(&dos.uid).unwrap_err().codigo(), "autenticacion");
    }

    #[test]
    fn busca_sin_acentos() {
        assert_eq!(simple("Ñúñez Ávila"), "nunez avila");
    }
}
