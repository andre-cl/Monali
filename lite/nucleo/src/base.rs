//! La base local. Nombres, contacto y texto clínico van en sobres; en claro solo quedan
//! identificadores, versiones y horarios.
//!
//! La contraseña y la llave de recuperación envuelven, cada una, la llave de la bóveda. Esa envuelve la
//! privada de la persona y las llaves de los expedientes, y cada expediente cifra lo suyo.

use std::cell::Cell;
use std::fs::{self, File, TryLockError};
use std::path::{Path, PathBuf};

use rusqlite::{Connection, OptionalExtension, params};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use zeroize::Zeroizing;

use crate::bitacora::{self, Accion, Bitacora, Estado, Evento, Filtro};
use crate::disco::{asegurar, borrar, mover, paso, solo_mio};
use crate::esquema::{self, MIGRACIONES, Migracion};
use crate::expediente::{LlaveExpediente, Parte};
use crate::identidad::Identidad;
use crate::llaves::{self, COSTO, Costo, Uid};
use crate::paquete::{MEM, OPS};
use crate::perfil::{Ajustes, Perfil};
use crate::sodio::{Llave, SAL};
use crate::testigo::{Cotejo, Testigo};
use crate::{Error, Resultado, clave, sobre};

const ARCHIVO: &str = "expedientes.sqlite3";
/// La base del prototipo: tenía otra jerarquía de llaves y no se convierte.
const PROTOTIPO: &str = "monali-lite.sqlite3";
/// Lo que se está armando. Si un apagón los deja, no sirven.
const NUEVA: &str = "nueva.sqlite3";
pub(crate) const COPIA: &str = "copia.sqlite3";
pub(crate) const RESTAURADA: &str = "restaurada.sqlite3";

const LLAVE: &str = "lite:boveda";
const PERFIL: &str = "perfil";
const AJUSTES: &str = "ajustes";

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

/// Con qué se abre la bóveda. Sin `Debug`: lleva la contraseña o la llave.
#[derive(Clone, Copy)]
pub enum Entrada<'a> {
    Clave(&'a str),
    Kit(&'a Llave),
}

/// Lo que hace falta para llegar a la llave de la bóveda; también va al principio de cada respaldo.
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Cuenta {
    pub(crate) uid: Uid,
    sal: [u8; SAL],
    ops: u32,
    mem: u32,
    clave: Vec<u8>,
    kit: Vec<u8>,
}

impl Cuenta {
    /// Atado a la bóveda: el sobre de otra no abre aquí.
    fn contexto(uid: &Uid) -> String {
        format!("{LLAVE}:{uid}")
    }

    fn nueva(boveda: &Llave, clave: &str, kit: &Llave, costo: Costo) -> Resultado<Self> {
        let uid = Uid::nuevo();
        let mut cuenta = Self { uid, sal: [0; SAL], ops: 0, mem: 0, clave: vec![], kit: vec![] };
        cuenta.poner_clave(boveda, clave, costo)?;
        cuenta.poner_kit(boveda, kit);
        Ok(cuenta)
    }

    fn poner_clave(&mut self, boveda: &Llave, clave: &str, costo: Costo) -> Resultado<()> {
        (self.sal, self.ops, self.mem) = (llaves::sal(), costo.ops, costo.mem);
        let llave = llaves::de_clave(clave, &self.sal, costo)?;
        self.clave = sobre::cifrar(&llave, "wrap", boveda, &Self::contexto(&self.uid));
        Ok(())
    }

    fn poner_kit(&mut self, boveda: &Llave, kit: &Llave) {
        self.kit = sobre::cifrar(kit, "recovery", boveda, &Self::contexto(&self.uid));
    }

    /// La llave de la bóveda.
    pub(crate) fn abrir(&self, con: Entrada<'_>) -> Resultado<Zeroizing<Llave>> {
        let contexto = Self::contexto(&self.uid);
        match con {
            Entrada::Kit(kit) => llave(sobre::abrir(kit, &self.kit, &contexto)?),
            Entrada::Clave(clave) => {
                // Un archivo armado a mano no debe poder pedir gigas de memoria.
                if !OPS.contains(&self.ops.into()) || !MEM.contains(&self.mem.into()) {
                    return Err(Error::Cripto("kdf"));
                }
                let costo = Costo { ops: self.ops, mem: self.mem };
                let envuelve = llaves::de_clave(clave, &self.sal, costo)?;
                llave(sobre::abrir(&envuelve, &self.clave, &contexto)?)
            }
        }
    }

    pub(crate) fn leer(con: &Connection) -> Resultado<Self> {
        let fila = con.query_row("SELECT uid, sal, ops, mem, clave, kit FROM cuenta", [], |f| {
            Ok((f.get::<_, String>(0)?, f.get(1)?, f.get(2)?, f.get(3)?, f.get(4)?, f.get(5)?))
        });
        let (uid, sal, ops, mem, clave, kit) = fila?;
        let uid = Uid::leer(&uid).ok_or(Error::Cripto("formato"))?;
        Ok(Self { uid, sal, ops, mem, clave, kit })
    }
}

/// Lo que salió de un sobre que guarda una llave.
pub(crate) fn llave(claro: Vec<u8>) -> Resultado<Zeroizing<Llave>> {
    let claro = Zeroizing::new(claro);
    Llave::try_from(claro.as_slice()).map(Zeroizing::new).map_err(|_| Error::Cripto("formato"))
}

/// La base abierta. Al soltarla se borran las llaves de la memoria y se libera el candado.
pub struct Boveda {
    pub(crate) con: Connection,
    pub(crate) dir: PathBuf,
    pub(crate) llave: Zeroizing<Llave>,
    pub(crate) bitacora: Bitacora,
    pub(crate) cotejo: Cell<Cotejo>,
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

/// En la carpeta hay una base del prototipo. No se abre ni se toca.
pub fn hay_prototipo(dir: &Path) -> bool {
    dir.join(PROTOTIPO).exists()
}

/// Prepara la carpeta para una base nueva y la aparta. Solo si no hay otra.
pub(crate) fn estrenar(dir: &Path) -> Resultado<File> {
    fs::create_dir_all(dir)?;
    solo_mio(dir, 0o700)?;
    let candado = candado(dir)?;
    if existe(dir) {
        return Err(Error::YaExiste);
    }
    limpiar(dir)?;
    Ok(candado)
}

fn candado(dir: &Path) -> Resultado<File> {
    let archivo = File::create(dir.join("candado"))?;
    match archivo.try_lock() {
        Ok(()) => Ok(archivo),
        Err(TryLockError::WouldBlock) => Err(Error::EnUso),
        Err(TryLockError::Error(e)) => Err(e.into()),
    }
}

/// Quita lo que un apagón haya dejado a medias.
fn limpiar(dir: &Path) -> Resultado<()> {
    for nombre in [NUEVA, COPIA, RESTAURADA] {
        borrar(&dir.join(nombre))?;
        borrar(&dir.join(format!("{nombre}-journal")))?;
    }
    Ok(())
}

/// Pone en su lugar una base completa que se armó aparte, con el ancla de su último evento. El testigo se
/// renueva antes que la base: si un apagón lo corta, el que haya sigue señalando un evento que está. Dice si
/// el testigo quedó renovado.
pub(crate) fn instalar(dir: &Path, armada: &Path, boveda: &Llave, testigo: &dyn Testigo) -> Resultado<bool> {
    let con = Connection::open(armada)?;
    let bitacora = Bitacora::nueva(boveda, dir);
    bitacora.anclar(&con)?;
    let renovado = bitacora.renovar(&con, testigo)?;
    paso("instalar: testigo renovado")?;
    con.close().map_err(|(_, e)| e)?;
    asegurar(armada)?;
    paso("instalar: base armada")?;
    mover(armada, &dir.join(ARCHIVO))?;
    paso("instalar: base en su lugar")?;
    Ok(renovado)
}

fn conectar(ruta: &Path) -> Resultado<Connection> {
    let con = Connection::open(ruta)?;
    // Los mismos PRAGMA que backend/config/env.py; secure_delete borra de verdad lo suprimido. Lo demás
    // es para que un commit esté en el disco antes que el ancla que lo señala (macOS pide fullfsync).
    con.execute_batch(
        "PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000; PRAGMA secure_delete=ON;
         PRAGMA synchronous=FULL; PRAGMA fullfsync=ON; PRAGMA checkpoint_fullfsync=ON;",
    )?;
    Ok(con)
}

impl Boveda {
    /// `kit`: la llave de recuperación, que la persona ya guardó.
    pub fn crear(
        dir: &Path,
        clave: &str,
        kit: &Llave,
        perfil: &Perfil,
        testigo: &dyn Testigo,
    ) -> Resultado<Self> {
        Self::crear_con(dir, clave, kit, perfil, testigo, COSTO, MIGRACIONES)
    }

    pub(crate) fn crear_con(
        dir: &Path,
        clave: &str,
        kit: &Llave,
        perfil: &Perfil,
        testigo: &dyn Testigo,
        costo: Costo,
        migraciones: &[Migracion],
    ) -> Resultado<Self> {
        let perfil = perfil.limpio()?;
        clave::revisar(clave, &perfil.conocidas())?;
        let candado = estrenar(dir)?;
        let llave = llaves::nueva();
        let cuenta = Cuenta::nueva(&llave, clave, kit, costo)?;
        let nueva = dir.join(NUEVA);
        let con = Connection::open(&nueva)?;
        solo_mio(&nueva, 0o600)?;
        paso("crear: archivo vacío")?;
        esquema::aplicar(&con, &llave, migraciones, 0)?;
        let boveda = Self::con(con, dir, llave, candado);
        let tx = boveda.con.unchecked_transaction()?;
        let privada = boveda.cifrar(Identidad::nueva().privada(), "user-private-key");
        tx.execute(
            "INSERT INTO cuenta VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
            params![
                cuenta.uid.to_string(),
                cuenta.sal,
                cuenta.ops,
                cuenta.mem,
                cuenta.clave,
                cuenta.kit,
                privada
            ],
        )?;
        boveda.guardar(PERFIL, &perfil)?;
        boveda.bitacora.empezar(&tx, Accion::Alta)?;
        tx.commit()?;
        let Self { con, llave, _candado: candado, .. } = boveda;
        con.close().map_err(|(_, e)| e)?;
        instalar(dir, &nueva, &llave, testigo)?;
        Ok(Self::con(conectar(&dir.join(ARCHIVO))?, dir, llave, candado))
    }

    pub fn abrir(dir: &Path, con: Entrada<'_>) -> Resultado<Self> {
        if !existe(dir) {
            return Err(Error::SinCuenta); // sin esto, SQLite crearía una base vacía
        }
        Self::abrir_con(dir, con, candado(dir)?, MIGRACIONES)
    }

    pub(crate) fn abrir_con(
        dir: &Path,
        entrada: Entrada<'_>,
        candado: File,
        migraciones: &[Migracion],
    ) -> Resultado<Self> {
        let ruta = dir.join(ARCHIVO);
        let version = esquema::version(&ruta, migraciones.len())?;
        let con = conectar(&ruta)?;
        let llave = Cuenta::leer(&con)?.abrir(entrada)?;
        limpiar(dir)?;
        if version < migraciones.len() {
            esquema::migrar(&con, &ruta, &llave, migraciones, version)?;
        }
        let boveda = Self::con(con, dir, llave, candado);
        boveda.juntos(|| {
            if version < migraciones.len() {
                let datos = [("de", version as i64), ("a", migraciones.len() as i64)];
                boveda.registrar(Accion::Migrar, "", &datos)?;
            }
            let kit = matches!(entrada, Entrada::Kit(_));
            boveda.registrar(Accion::Entrar, "", if kit { &[("kit", 1)] } else { &[] })
        })?;
        Ok(boveda)
    }

    fn con(con: Connection, dir: &Path, llave: Zeroizing<Llave>, candado: File) -> Self {
        let bitacora = Bitacora::nueva(&llave, dir);
        Self { con, dir: dir.into(), bitacora, cotejo: Cell::default(), llave, _candado: candado }
    }

    /// Quien lo pide puede abrir la bóveda.
    pub fn comprobar(&self, actual: Entrada<'_>) -> Resultado<()> {
        Cuenta::leer(&self.con)?.abrir(actual).map(drop)
    }

    /// Cambia la contraseña, la llave de recuperación o las dos, en un solo paso: con lo de antes o con
    /// lo nuevo, siempre hay cómo entrar. `actual` comprueba que quien lo pide puede abrir la bóveda.
    pub fn cambiar(&self, actual: Entrada<'_>, clave: Option<&str>, kit: Option<&Llave>) -> Resultado<()> {
        self.cambiar_con(actual, clave, kit, COSTO)
    }

    pub(crate) fn cambiar_con(
        &self,
        actual: Entrada<'_>,
        clave: Option<&str>,
        kit: Option<&Llave>,
        costo: Costo,
    ) -> Resultado<()> {
        let mut cuenta = Cuenta::leer(&self.con)?;
        cuenta.abrir(actual)?;
        if let Some(clave) = clave {
            clave::revisar(clave, &self.perfil()?.conocidas())?;
            cuenta.poner_clave(&self.llave, clave, costo)?;
        }
        if let Some(kit) = kit {
            cuenta.poner_kit(&self.llave, kit);
        }
        let accion = match (clave, kit) {
            (Some(_), Some(_)) => Accion::Recuperar,
            (Some(_), None) => Accion::CambiarClave,
            _ => Accion::CambiarKit,
        };
        self.juntos(|| {
            self.con.execute(
                "UPDATE cuenta SET sal = ?, ops = ?, mem = ?, clave = ?, kit = ?",
                params![cuenta.sal, cuenta.ops, cuenta.mem, cuenta.clave, cuenta.kit],
            )?;
            self.registrar(accion, "", &[])
        })?;
        paso("cambiar: guardado")?;
        // El cambio ya está hecho: que falle la limpieza no debe hacer creer que no.
        let _ = self.olvidar_lo_anterior();
        Ok(())
    }

    /// Quita lo que todavía abre con la contraseña o el kit de antes: las páginas viejas del WAL y las
    /// copias previas a migrar.
    fn olvidar_lo_anterior(&self) -> Resultado<()> {
        self.con.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(()))?;
        paso("cambiar: WAL vacío")?;
        for copia in esquema::copias(&self.dir)? {
            borrar(&copia)?;
            paso("cambiar: copia vieja borrada")?;
        }
        Ok(())
    }

    /// El par de llaves de la persona.
    pub fn identidad(&self) -> Resultado<Identidad> {
        let sobre: Vec<u8> = self.con.query_row("SELECT privada FROM cuenta", [], |f| f.get(0))?;
        Ok(Identidad::de_privada(llave(sobre::abrir(&self.llave, &sobre, "user-private-key")?)?))
    }

    pub fn perfil(&self) -> Resultado<Perfil> {
        self.leer(PERFIL)?.ok_or(Error::SinCuenta)
    }

    pub fn guardar_perfil(&self, perfil: &Perfil) -> Resultado<()> {
        let perfil = perfil.limpio()?;
        self.juntos(|| {
            self.guardar(PERFIL, &perfil)?;
            self.registrar(Accion::Perfil, "", &[])
        })
    }

    pub fn ajustes(&self) -> Resultado<Ajustes> {
        Ok(self.leer(AJUSTES)?.unwrap_or_default())
    }

    pub fn guardar_ajustes(&self, ajustes: &Ajustes) -> Resultado<()> {
        self.juntos(|| {
            self.guardar(AJUSTES, ajustes)?;
            self.registrar(Accion::Ajustes, "", &[])
        })
    }

    pub(crate) fn guardar(&self, nombre: &str, dato: &impl Serialize) -> Resultado<()> {
        self.con.execute(
            "INSERT INTO ajuste VALUES (?1, ?2) ON CONFLICT (nombre) DO UPDATE SET sobre = ?2",
            params![nombre, self.cifrar_json(dato, &format!("lite:{nombre}"))?],
        )?;
        Ok(())
    }

    pub(crate) fn leer<T: DeserializeOwned>(&self, nombre: &str) -> Resultado<Option<T>> {
        let consulta = "SELECT sobre FROM ajuste WHERE nombre = ?";
        let sobre: Option<Vec<u8>> = self.con.query_row(consulta, [nombre], |f| f.get(0)).optional()?;
        sobre.map(|s| self.abrir_json(&s, &format!("lite:{nombre}"))).transpose()
    }

    fn cifrar(&self, claro: &[u8], contexto: &str) -> Vec<u8> {
        sobre::cifrar(&self.llave, LLAVE, claro, contexto)
    }

    fn cifrar_json(&self, dato: &impl Serialize, contexto: &str) -> Resultado<Vec<u8>> {
        let json = Zeroizing::new(serde_json::to_vec(dato).map_err(|_| Error::Cripto("formato"))?);
        Ok(self.cifrar(&json, contexto))
    }

    fn abrir_json<T: DeserializeOwned>(&self, sobre: &[u8], contexto: &str) -> Resultado<T> {
        let claro = Zeroizing::new(sobre::abrir(&self.llave, sobre, contexto)?);
        serde_json::from_slice(&claro).map_err(|_| Error::Cripto("formato"))
    }

    pub fn guardar_paciente(&self, p: &Paciente) -> Resultado<()> {
        self.juntos(|| {
            let sobre = self.cifrar_json(p, &format!("lite:paciente:{}", p.uid))?;
            let cambiados =
                self.con.execute("UPDATE paciente SET sobre = ?2 WHERE uid = ?1", params![p.uid, sobre])?;
            if cambiados > 0 {
                return self.registrar(Accion::PacienteEditar, &p.uid, &[]);
            }
            self.con.execute("INSERT INTO paciente VALUES (?, ?)", params![p.uid, sobre])?;
            self.registrar(Accion::PacienteAlta, &p.uid, &[])
        })
    }

    /// Todos, por apellido. Se abren en memoria: la búsqueda por nombre no puede hacerse en SQL.
    pub fn pacientes(&self) -> Resultado<Vec<Paciente>> {
        let mut consulta = self.con.prepare("SELECT uid, sobre FROM paciente")?;
        let filas = consulta.query_map([], |f| Ok((f.get::<_, String>(0)?, f.get::<_, Vec<u8>>(1)?)))?;
        let mut out = vec![];
        for fila in filas {
            let (uid, dato) = fila?;
            let p: Paciente = self.abrir_json(&dato, &format!("lite:paciente:{uid}"))?;
            out.push(Paciente { uid, ..p });
        }
        out.sort_by_cached_key(|p| simple(&format!("{} {}", p.apellidos, p.nombres)));
        Ok(out)
    }

    /// El expediente del paciente con su llave más reciente.
    ///
    /// shortcut: uno por paciente y con una sola nota; cuando haya varios, quien llama dirá cuál.
    fn expediente(&self, paciente: &str) -> Resultado<Option<(Uid, LlaveExpediente)>> {
        let fila = self.con.query_row(
            "SELECT e.uid, l.version, l.sobre FROM expediente e JOIN llave_expediente l ON l.expediente = e.uid
             WHERE e.paciente = ? ORDER BY l.version DESC LIMIT 1",
            [paciente],
            |f| Ok((f.get::<_, String>(0)?, f.get(1)?, f.get::<_, Vec<u8>>(2)?)),
        );
        let Some((uid, version, sobre)) = fila.optional()? else { return Ok(None) };
        let uid = Uid::leer(&uid).ok_or(Error::Cripto("formato"))?;
        let llave = llave(sobre::abrir(&self.llave, &sobre, &contexto_llave(&uid, version))?)?;
        Ok(Some((uid.clone(), LlaveExpediente::de(uid, version, llave))))
    }

    fn abrir_expediente(&self, paciente: &str) -> Resultado<(Uid, LlaveExpediente)> {
        if let Some(ya) = self.expediente(paciente)? {
            return Ok(ya);
        }
        let uid = Uid::nuevo();
        let llave = LlaveExpediente::nueva(uid.clone());
        self.con.execute("INSERT INTO expediente VALUES (?, ?)", [&uid.to_string(), paciente])?;
        let sobre = self.cifrar(llave.llave(), &contexto_llave(&uid, 1));
        self.con.execute("INSERT INTO llave_expediente VALUES (?, 1, ?)", params![uid.to_string(), sobre])?;
        self.registrar(Accion::ExpedienteAlta, &uid.to_string(), &[])?;
        Ok((uid, llave))
    }

    pub fn guardar_nota(&self, paciente: &str, texto: &str) -> Resultado<()> {
        self.juntos(|| {
            let (expediente, llave) = self.abrir_expediente(paciente)?;
            let (uid, rev) = self.lugar_nota(&expediente)?.unwrap_or((Uid::nuevo(), 0));
            let rev = rev + 1;
            let sobre = llave.cifrar(Parte::Nota { uid: &uid, rev }, texto.as_bytes());
            self.con.execute(
                "INSERT INTO nota VALUES (?1, ?2, ?3, ?4) ON CONFLICT (uid) DO UPDATE SET rev = ?3, sobre = ?4",
                params![uid.to_string(), expediente.to_string(), rev, sobre],
            )?;
            self.registrar(Accion::NotaBorrador, &uid.to_string(), &[("rev", rev.into())])
        })
    }

    fn lugar_nota(&self, expediente: &Uid) -> Resultado<Option<(Uid, u32)>> {
        let consulta = "SELECT uid, rev FROM nota WHERE expediente = ?";
        let fila = self
            .con
            .query_row(consulta, [expediente.to_string()], |f| Ok((f.get::<_, String>(0)?, f.get(1)?)));
        let Some((uid, rev)) = fila.optional()? else { return Ok(None) };
        Ok(Some((Uid::leer(&uid).ok_or(Error::Cripto("formato"))?, rev)))
    }

    /// Abre al paciente: su nota, vacía si todavía no tiene. Queda en la bitácora.
    pub fn nota(&self, paciente: &str) -> Resultado<String> {
        self.juntos(|| {
            self.registrar(Accion::PacienteVer, paciente, &[])?;
            let Some((expediente, llave)) = self.expediente(paciente)? else { return Ok(String::new()) };
            let Some((uid, rev)) = self.lugar_nota(&expediente)? else { return Ok(String::new()) };
            let consulta = "SELECT sobre FROM nota WHERE uid = ?";
            let sobre: Vec<u8> = self.con.query_row(consulta, [uid.to_string()], |f| f.get(0))?;
            let claro = llave.abrir(Parte::Nota { uid: &uid, rev }, &sobre)?;
            String::from_utf8(claro.to_vec()).map_err(|_| Error::Cripto("formato"))
        })
    }

    pub fn agendar(&self, c: &Cita) -> Resultado<()> {
        self.juntos(|| {
            let uid = llaves::uid();
            self.con
                .execute("INSERT INTO cita VALUES (?, ?, ?, ?)", params![uid, c.paciente, c.inicio, c.fin])?;
            self.registrar(Accion::CitaAlta, &uid, &[])
        })
    }

    /// Citas que empiezan en `[desde, hasta)`. Queda en la bitácora.
    pub fn citas(&self, desde: i64, hasta: i64) -> Resultado<Vec<Cita>> {
        self.juntos(|| {
            self.registrar(Accion::AgendaVer, "", &[])?;
            let mut consulta = self.con.prepare(
                "SELECT paciente, inicio, fin FROM cita WHERE inicio >= ? AND inicio < ? ORDER BY inicio",
            )?;
            let filas = consulta.query_map([desde, hasta], |f| {
                Ok(Cita { paciente: f.get(0)?, inicio: f.get(1)?, fin: f.get(2)? })
            })?;
            Ok(filas.collect::<Result<_, _>>()?)
        })
    }

    /// Agrega un evento a la bitácora. `datos` solo admite números: nada que identifique a nadie.
    pub fn registrar(&self, accion: Accion, objeto: &str, datos: &[(&str, i64)]) -> Resultado<()> {
        self.juntos(|| self.bitacora.agregar(&self.con, accion, objeto, datos))
    }

    /// Los eventos más recientes que pasan el filtro.
    pub fn eventos(&self, filtro: &Filtro<'_>, limite: u32) -> Resultado<Vec<Evento>> {
        bitacora::listar(&self.con, filtro, limite)
    }

    /// Recorre la bitácora completa.
    pub fn verificar_bitacora(&self) -> Resultado<Estado> {
        // Registrarlo revisa también el ancla.
        self.registrar(Accion::Verificar, "", &[])?;
        Ok(match self.bitacora.verificar(&self.con)? {
            Estado::Integra(n) if matches!(self.cotejo.get(), Cotejo::NoSeSabe | Cotejo::Perdido) => {
                Estado::SinTestigo(n)
            }
            estado => estado,
        })
    }

    /// Todo o nada. Dentro de otro `juntos` se suma a su transacción.
    pub fn juntos<T>(&self, trabajo: impl FnOnce() -> Resultado<T>) -> Resultado<T> {
        if !self.con.is_autocommit() {
            return trabajo();
        }
        let tx = self.con.unchecked_transaction()?;
        let valor = trabajo()?;
        tx.commit()?;
        paso("juntos: commit")?;
        // Ya está guardado: si el ancla no se pudo escribir se queda la anterior, que sigue siendo buena.
        let _ = self.bitacora.anclar(&self.con);
        Ok(valor)
    }
}

fn contexto_llave(expediente: &Uid, version: u32) -> String {
    format!("lite:llave:{expediente}:{version}")
}

/// Minúsculas y sin acentos, para ordenar y buscar: «Núñez» se encuentra con «nunez».
pub fn simple(texto: &str) -> String {
    use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};
    texto.nfd().filter(|c| !is_combining_mark(*c)).collect::<String>().to_lowercase()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pruebas::{
        BARATO, CLAVE, INICIO, KIT, NOTA, OTRA, abre, archivos, contiene, crear, llena, mudo, nada_legible,
        paciente, perfil,
    };

    fn codigo<T>(r: Resultado<T>) -> &'static str {
        r.err().map_or("", |e| e.codigo())
    }

    fn con_kit(dir: &Path, kit: &Llave) -> Resultado<Boveda> {
        Boveda::abrir(dir, Entrada::Kit(kit))
    }

    #[test]
    fn guarda_cierra_y_vuelve_a_abrir() {
        let dir = tempfile::tempdir().unwrap();
        let p = {
            let (b, p) = llena(dir.path());
            b.guardar_nota(&p.uid, "borrador").unwrap();
            b.guardar_nota(&p.uid, NOTA).unwrap();
            p
        };
        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(b.pacientes().unwrap(), std::slice::from_ref(&p));
        assert_eq!(b.nota(&p.uid).unwrap(), NOTA);
        assert_eq!(b.citas(INICIO, INICIO + 1).unwrap().len(), 1);
        assert_eq!(b.citas(0, INICIO).unwrap().len(), 0);

        let cambiado = Paciente { nombres: "Zoé".into(), ..p.clone() };
        b.guardar_paciente(&cambiado).unwrap();
        assert_eq!(b.pacientes().unwrap(), [cambiado]);
        let nuevo = paciente();
        b.guardar_paciente(&nuevo).unwrap();
        assert_eq!(b.nota(&nuevo.uid).unwrap(), "", "sin expediente");
        b.abrir_expediente(&nuevo.uid).unwrap();
        assert_eq!(b.nota(&nuevo.uid).unwrap(), "", "sin nota");
        assert_eq!(format!("{b:?}"), "Boveda");
    }

    #[test]
    fn otra_clave_no_abre_y_sin_cuenta_no_crea_nada() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(codigo(abre(dir.path(), CLAVE)), "sin_cuenta");
        assert!(!existe(dir.path()));
        let con =
            |clave: &str| Boveda::crear_con(dir.path(), clave, &KIT, &perfil(), &mudo(), BARATO, MIGRACIONES);
        assert_eq!(codigo(con("corta")), "clave_corta");
        assert_eq!(codigo(con("Mariana Sintética 7654321")), "clave_debil", "son datos del perfil");
        let sin_nombre = Perfil { nombre: " ".into(), ..perfil() };
        assert_eq!(codigo(Boveda::crear(dir.path(), CLAVE, &KIT, &sin_nombre, &mudo())), "nombre");
        assert!(archivos(dir.path()).is_empty(), "nada escrito");
        drop(crear(dir.path()).unwrap());
        assert_eq!(codigo(abre(dir.path(), OTRA)), "autenticacion");
        assert_eq!(codigo(con_kit(dir.path(), &[8; 32])), "autenticacion");
        assert_eq!(codigo(crear(dir.path())), "ya_existe");
        abre(dir.path(), CLAVE).unwrap();
    }

    #[test]
    fn la_cuenta_nueva_usa_el_costo_de_monali() {
        let dir = tempfile::tempdir().unwrap();
        let b = Boveda::crear(dir.path(), CLAVE, &KIT, &perfil(), &mudo()).unwrap();
        let costo = || Cuenta::leer(&b.con).map(|c| (c.ops, c.mem)).ok();
        assert_eq!(costo(), Some((3, 64 * 1024 * 1024)));
        b.cambiar(Entrada::Clave(CLAVE), Some(OTRA), None).unwrap();
        assert_eq!(costo(), Some((3, 64 * 1024 * 1024)));
    }

    #[test]
    fn dos_copias_a_la_vez_no() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        assert_eq!(codigo(abre(dir.path(), CLAVE)), "en_uso");
        drop(b);
        abre(dir.path(), CLAVE).unwrap();
    }

    #[test]
    fn en_el_disco_no_queda_nada_legible() {
        let dir = tempfile::tempdir().unwrap();
        let (b, _) = llena(dir.path());
        let carpeta = Some("/media/Mariana/Jacaranda".into());
        b.guardar_ajustes(&Ajustes { carpeta, ..Ajustes::default() }).unwrap();
        let bytes: usize = archivos(dir.path()).iter().map(|(_, b)| b.len()).sum();
        assert!(
            bytes > 4096 && archivos(dir.path()).iter().any(|(n, b)| n.ends_with("-wal") && !b.is_empty())
        );
        nada_legible(dir.path());
        drop(b);
        nada_legible(dir.path());
    }

    #[test]
    fn un_sobre_movido_a_otro_paciente_no_abre() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let (uno, dos) = (paciente(), paciente());
        for p in [&uno, &dos] {
            b.guardar_paciente(p).unwrap();
            b.guardar_nota(&p.uid, &p.uid).unwrap();
        }
        let nota = "(SELECT uid FROM expediente WHERE paciente = ?)";
        let mover = format!(
            "UPDATE nota SET sobre = (SELECT sobre FROM nota WHERE expediente = {nota}) WHERE expediente = {nota}"
        );
        b.con.execute(&mover, [&uno.uid, &dos.uid]).unwrap();
        assert_eq!(codigo(b.nota(&dos.uid)), "autenticacion");
        // Tampoco la llave de un expediente sirve en otro.
        b.con
            .execute("UPDATE llave_expediente SET sobre = (SELECT sobre FROM llave_expediente LIMIT 1)", [])
            .unwrap();
        let abren = [&uno, &dos].map(|p| b.expediente(&p.uid).is_ok());
        assert_eq!(abren.iter().filter(|a| **a).count(), 1);
    }

    #[test]
    fn cada_llave_envuelve_a_la_siguiente() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let uno = |sql: &str| b.con.query_row(sql, [], |f| f.get::<_, Vec<u8>>(0)).unwrap();
        let id = |sobre: Vec<u8>| sobre::key_id(&sobre).unwrap();
        assert_eq!(id(uno("SELECT clave FROM cuenta")), "wrap");
        assert_eq!(id(uno("SELECT kit FROM cuenta")), "recovery");
        assert_eq!(id(uno("SELECT privada FROM cuenta")), "lite:boveda");
        assert_eq!(id(uno("SELECT sobre FROM llave_expediente")), "lite:boveda");
        let (expediente, _) = b.expediente(&p.uid).unwrap().unwrap();
        assert_eq!(id(uno("SELECT sobre FROM nota")), format!("rec:{}:1", expediente.hex()));
        let publica = b.identidad().unwrap().publica;
        drop(b);
        assert_eq!(abre(dir.path(), CLAVE).unwrap().identidad().unwrap().publica, publica);
    }

    #[test]
    fn con_la_clave_olvidada_el_kit_abre_y_el_anterior_ya_no() {
        let dir = tempfile::tempdir().unwrap();
        let p = llena(dir.path()).1;
        let nuevo = [9; 32];
        {
            let b = con_kit(dir.path(), &KIT).unwrap();
            assert_eq!(b.nota(&p.uid).unwrap(), NOTA);
            b.cambiar_con(Entrada::Kit(&KIT), Some(OTRA), Some(&nuevo), BARATO).unwrap();
        }
        assert_eq!(codigo(con_kit(dir.path(), &KIT)), "autenticacion");
        assert_eq!(codigo(abre(dir.path(), CLAVE)), "autenticacion");
        assert_eq!(con_kit(dir.path(), &nuevo).unwrap().nota(&p.uid).unwrap(), NOTA);
        assert_eq!(abre(dir.path(), OTRA).unwrap().nota(&p.uid).unwrap(), NOTA);
    }

    #[test]
    fn cambiar_pide_lo_actual_y_no_deja_rastro_de_lo_anterior() {
        let dir = tempfile::tempdir().unwrap();
        let (b, _) = llena(dir.path());
        let cambiar = |con, clave, kit| codigo(b.cambiar_con(con, clave, kit, BARATO));
        assert_eq!(cambiar(Entrada::Clave(OTRA), Some(OTRA), None), "autenticacion");
        assert_eq!(codigo(b.comprobar(Entrada::Clave(OTRA))), "autenticacion");
        b.comprobar(Entrada::Clave(CLAVE)).unwrap();
        assert_eq!(cambiar(Entrada::Clave(CLAVE), Some("Mariana Sintética 1"), None), "clave_debil");
        let copia = dir.path().join("antes-de-migrar-v1.sqlite3");
        fs::write(&copia, "una copia que abre con lo de antes").unwrap();
        let antes = Cuenta::leer(&b.con).unwrap();
        assert_eq!(cambiar(Entrada::Clave(CLAVE), Some(OTRA), None), "");
        assert!(!copia.exists());
        assert_eq!(cambiar(Entrada::Clave(OTRA), None, Some(&[9; 32])), "");
        for (nombre, bytes) in archivos(dir.path()) {
            assert!(!contiene(&bytes, &antes.clave) && !contiene(&bytes, &antes.kit), "{nombre}");
        }
        drop(b);
        assert_eq!(codigo(abre(dir.path(), CLAVE)), "autenticacion");
        assert_eq!(codigo(con_kit(dir.path(), &KIT)), "autenticacion");
        let b = abre(dir.path(), OTRA).unwrap();
        let acciones: Vec<_> =
            b.eventos(&Filtro::default(), 4).unwrap().into_iter().map(|e| e.accion).collect();
        assert_eq!(acciones, ["auth.login", "auth.kit", "auth.contrasena", "agenda.alta"]);
    }

    #[test]
    fn el_perfil_y_los_ajustes_se_guardan() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        assert!(b.perfil().unwrap() == perfil() && b.ajustes().unwrap() == Ajustes::default());
        let nuevo = Perfil { nombre: " Otra Sintética ".into(), ..perfil() };
        b.guardar_perfil(&nuevo).unwrap();
        assert_eq!(codigo(b.guardar_perfil(&Perfil { cedula: "1".into(), ..nuevo })), "cedula");
        assert_eq!(b.perfil().unwrap().nombre, "Otra Sintética");
        let ajustes =
            Ajustes { bloqueo: 0, carpeta: Some("/media/usb".into()), automatico: false, conservar: 3 };
        b.guardar_ajustes(&ajustes).unwrap();
        assert!(b.ajustes().unwrap() == ajustes);
    }

    #[test]
    fn una_base_del_prototipo_o_mas_nueva_queda_intacta() {
        let dir = tempfile::tempdir().unwrap();
        let ruta = dir.path().join(ARCHIVO);
        // Como la del prototipo, con la que se confundiría si alguien le cambia el nombre.
        let con = Connection::open(&ruta).unwrap();
        con.execute_batch("PRAGMA journal_mode=WAL; CREATE TABLE cuenta (id INTEGER PRIMARY KEY)").unwrap();
        drop(con);
        let intacta = |esperado: &str| {
            let antes = archivos(dir.path());
            assert_eq!(codigo(abre(dir.path(), CLAVE)), esperado);
            let despues: Vec<_> = archivos(dir.path()).into_iter().filter(|(n, _)| n != "candado").collect();
            assert!(antes.into_iter().filter(|(n, _)| n != "candado").eq(despues), "{esperado}");
        };
        intacta("base_ajena");
        fs::write(&ruta, "no es una base").unwrap();
        intacta("base_ajena");
        fs::remove_file(&ruta).unwrap();

        assert!(!hay_prototipo(dir.path()));
        fs::write(dir.path().join(PROTOTIPO), "prototipo").unwrap();
        assert!(hay_prototipo(dir.path()) && !existe(dir.path()));
        drop(crear(dir.path()).unwrap());
        assert_eq!(fs::read(dir.path().join(PROTOTIPO)).unwrap(), b"prototipo");

        let con = Connection::open(&ruta).unwrap();
        con.execute_batch("PRAGMA journal_mode=DELETE; PRAGMA user_version=99").unwrap();
        drop(con);
        intacta("mas_nueva");
        let con = Connection::open(&ruta).unwrap();
        con.execute_batch("PRAGMA user_version=0").unwrap();
        drop(con);
        intacta("base_ajena");
    }

    #[test]
    fn una_cuenta_que_pide_demasiada_memoria_no_se_intenta() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        b.con.execute("UPDATE cuenta SET mem = 4000000000", []).unwrap();
        drop(b);
        assert_eq!(codigo(abre(dir.path(), CLAVE)), "kdf");
        con_kit(dir.path(), &KIT).unwrap();
    }

    #[test]
    fn lo_que_no_mide_como_llave_no_es_una() {
        assert_eq!(codigo(llave(vec![1; 31])), "formato");
    }

    #[test]
    fn juntos_es_todo_o_nada() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let falla: Resultado<()> = b.juntos(|| {
            b.guardar_paciente(&paciente())?;
            Err(Error::NoCoincide)
        });
        assert_eq!(codigo(falla), "no_coincide");
        assert!(b.pacientes().unwrap().is_empty());
        assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Integra(2)));
    }

    #[test]
    fn busca_sin_acentos() {
        let p = crate::pruebas::paciente();
        assert_eq!(p.nombre(), format!("{} {}", p.nombres, p.apellidos));
        assert_eq!(simple("Ñúñez Ávila"), "nunez avila");
    }
}
