//! Respaldos: una copia completa de la base en una carpeta que elige la persona.
//!
//! La base deja horarios en claro, así que la copia va cifrada entera:
//! `MAGIC(16, el último byte es la versión) | largo u32 | cabecera JSON | cabecera del flujo(24) | trozos
//! de 64 KiB (+17), el último marcado`. La cabecera trae los mismos sobres que la base: se abre con la
//! contraseña o el kit de cuando se hizo. Cada trozo lleva como datos asociados todo lo de antes del flujo.

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use rusqlite::{Connection, OpenFlags, OptionalExtension};
use serde::{Deserialize, Serialize};
use zeroize::Zeroizing;

use crate::base::{self, Boveda, COPIA, Cuenta, Entrada, RESTAURADA};
use crate::bitacora::{Accion, cambios};
use crate::disco::{borrar, con_final, mover, paso, solo_mio};
use crate::esquema::{self, MIGRACIONES};
use crate::sodio::{CABECERA_FLUJO, ETIQUETA_FLUJO, Flujo, Llave};
use crate::testigo::Testigo;
use crate::{Error, Resultado, llaves, sobre};

const MAGIC: &[u8; 16] = b"MONALI-RESPALDO\x01";
const TROZO: usize = 64 * 1024;
const CABECERA_MAXIMA: u32 = 64 * 1024;
const LLAVE: &str = "lite:boveda";
pub const EXTENSION: &str = "monali-respaldo";
const PARCIAL: &str = ".parcial";
/// Al bloquear solo se respalda si el último ya tiene casi un día, como en Monali; al cerrar, siempre.
const RECIENTE: i64 = 23 * 60 * 60 * 1000;

const FORMATO: Error = Error::Respaldo("formato");
const DANADO: Error = Error::Respaldo("danado");

#[derive(Serialize, Deserialize)]
struct Cabecera {
    /// Milisegundos UTC.
    creado: i64,
    cuenta: Cuenta,
    /// La llave de este archivo, envuelta con la de la bóveda.
    llave: Vec<u8>,
}

impl Cabecera {
    fn contexto(&self) -> String {
        format!("lite:respaldo:{}:{}", self.cuenta.uid, self.creado)
    }

    /// Solo abre con la bóveda que lo hizo: también sirve para saber que un archivo es nuestro.
    fn llave(&self, boveda: &Llave) -> Resultado<Zeroizing<Llave>> {
        base::llave(sobre::abrir(boveda, &self.llave, &self.contexto())?)
    }
}

/// Un respaldo abierto hasta donde empieza lo cifrado.
struct Archivo {
    entrada: File,
    cabecera: Cabecera,
    prefijo: Vec<u8>,
    quedan: u64,
}

impl Archivo {
    fn abrir(ruta: &Path) -> Resultado<Self> {
        let mut entrada = File::open(ruta)?;
        let total = entrada.metadata()?.len();
        let mut prefijo = vec![0; MAGIC.len() + 4];
        entrada.read_exact(&mut prefijo).map_err(|_| FORMATO)?;
        let (magic, largo) = prefijo.split_at(MAGIC.len());
        if magic[..15] != MAGIC[..15] {
            return Err(FORMATO);
        }
        if magic[15] != MAGIC[15] {
            return Err(Error::Respaldo("version"));
        }
        let largo = u32::from_le_bytes([largo[0], largo[1], largo[2], largo[3]]);
        if largo > CABECERA_MAXIMA {
            return Err(FORMATO);
        }
        let mut json = vec![0; largo as usize];
        entrada.read_exact(&mut json).map_err(|_| FORMATO)?;
        let cabecera = serde_json::from_slice(&json).map_err(|_| FORMATO)?;
        prefijo.extend(json);
        let quedan = total.saturating_sub(prefijo.len() as u64);
        Ok(Self { entrada, cabecera, prefijo, quedan })
    }

    /// Le da a `salida` cada trozo, ya comprobado. Termina bien solo si el archivo está completo.
    fn descifrar(mut self, llave: &Llave, mut salida: impl FnMut(&[u8]) -> Resultado<()>) -> Resultado<()> {
        let mut inicio = [0; CABECERA_FLUJO];
        self.entrada.read_exact(&mut inicio).map_err(|_| DANADO)?;
        self.quedan = self.quedan.saturating_sub(CABECERA_FLUJO as u64);
        let mut flujo = Flujo::abrir(llave, &inicio);
        loop {
            let largo = self.quedan.min((TROZO + ETIQUETA_FLUJO) as u64);
            let mut trozo = vec![0; largo as usize];
            self.entrada.read_exact(&mut trozo)?;
            self.quedan -= largo;
            let (claro, fin) = flujo.jalar(&trozo, &self.prefijo).ok_or(DANADO)?;
            if fin != (self.quedan == 0) {
                return Err(DANADO); // cortado, o con algo pegado al final
            }
            salida(&claro)?;
            if fin {
                return Ok(());
            }
        }
    }
}

/// La base de una copia está sana, Lite la entiende y la abre esta bóveda.
fn revisar(ruta: &Path, boveda: &Llave) -> Resultado<()> {
    esquema::version(ruta, MIGRACIONES.len())?;
    let con = Connection::open_with_flags(ruta, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let sana: String = con.query_row("PRAGMA integrity_check(1)", [], |f| f.get(0))?;
    let privada: Vec<u8> = con.query_row("SELECT privada FROM cuenta", [], |f| f.get(0))?;
    let abre = sobre::abrir(boveda, &privada, "user-private-key").map(Zeroizing::new).is_ok();
    if sana == "ok" && abre { Ok(()) } else { Err(DANADO) }
}

/// Hace un respaldo en `carpeta`, lo vuelve a leer y borra los que pasen de `conservar`.
pub fn crear(b: &Boveda, carpeta: &Path, conservar: u32) -> Resultado<PathBuf> {
    // No se crea: si falta la USB, quedaría en el disco de la computadora sin que nadie lo note.
    if !carpeta.is_dir() {
        return Err(Error::SinCarpeta);
    }
    // La copia sin cifrar por fuera nunca sale de la carpeta de datos.
    let copia = b.dir.join(COPIA);
    let creado = jiff::Zoned::now();
    let nombre = format!("monali-lite {}.{EXTENSION}", creado.strftime("%Y-%m-%d %H-%M-%S.%3f"));
    let ruta = carpeta.join(nombre);
    let parcial = con_final(&ruta, PARCIAL);
    let hecho = escribir(b, &copia, &parcial, creado.timestamp().as_millisecond()).and_then(|()| {
        mover(&parcial, &ruta)?;
        paso("respaldar: archivo en su lugar")
    });
    borrar(&copia)?;
    if hecho.is_err() {
        let _ = borrar(&parcial); // si la USB ya no está, tampoco se puede borrar
    }
    hecho?;
    paso("respaldar: sin la copia")?;
    let borrados = depurar(b, carpeta, &ruta, conservar);
    b.registrar(Accion::Respaldar, "", &[("borrados", borrados)])?;
    Ok(ruta)
}

fn escribir(b: &Boveda, copia: &Path, parcial: &Path, creado: i64) -> Resultado<()> {
    esquema::copiar(&b.con, copia)?;
    solo_mio(copia, 0o600)?;
    paso("respaldar: copia de la base")?;
    revisar(copia, &b.llave)?;

    let mut salida = File::create(parcial)?;
    cifrar(b, File::open(copia)?, creado, &mut salida)?;
    salida.sync_all()?;
    drop(salida);
    paso("respaldar: archivo escrito")?;

    // Se lee como lo leerá quien restaure, y debe dar la misma base.
    let mut original = File::open(copia)?;
    let escrito = Archivo::abrir(parcial)?;
    let llave = escrito.cabecera.llave(&b.llave)?;
    escrito.descifrar(&llave, |trozo| {
        let mut esperado = vec![0; trozo.len()];
        original.read_exact(&mut esperado)?;
        if trozo == esperado { Ok(()) } else { Err(DANADO) }
    })
}

fn cifrar(b: &Boveda, mut base: impl Read, creado: i64, salida: &mut impl Write) -> Resultado<()> {
    let llave = llaves::nueva();
    let mut cabecera = Cabecera { creado, cuenta: Cuenta::leer(&b.con)?, llave: vec![] };
    cabecera.llave = sobre::cifrar(&b.llave, LLAVE, &*llave, &cabecera.contexto());
    let json = serde_json::to_vec(&cabecera).map_err(|_| FORMATO)?;
    let prefijo = [&MAGIC[..], &(json.len() as u32).to_le_bytes(), &json].concat();
    let (mut flujo, inicio) = Flujo::cifrar(&llave);
    salida.write_all(&prefijo)?;
    salida.write_all(&inicio)?;
    paso("respaldar: archivo a medias")?;
    let mut leer = || -> Resultado<Vec<u8>> {
        let mut trozo = Vec::with_capacity(TROZO);
        base.by_ref().take(TROZO as u64).read_to_end(&mut trozo)?;
        Ok(trozo)
    };
    let mut trozo = leer()?;
    loop {
        let sigue = leer()?;
        salida.write_all(&flujo.empujar(&trozo, &prefijo, sigue.is_empty()))?;
        if sigue.is_empty() {
            return Ok(());
        }
        trozo = sigue;
    }
}

/// Borra los respaldos más viejos de esta bóveda y lo que haya quedado a medias. Cualquier archivo que
/// no se compruebe que es nuestro se queda. Devuelve cuántos borró.
fn depurar(b: &Boveda, carpeta: &Path, nuevo: &Path, conservar: u32) -> i64 {
    let (mut completos, mut sobran) = (vec![], vec![]);
    for archivo in fs::read_dir(carpeta).into_iter().flatten().flatten() {
        let (ruta, nombre) = (archivo.path(), archivo.file_name().to_string_lossy().into_owned());
        let entero = nombre.ends_with(&format!(".{EXTENSION}"));
        let normal = archivo.file_type().is_ok_and(|t| t.is_file());
        if !normal || ruta == nuevo || !(entero || nombre.ends_with(&format!(".{EXTENSION}{PARCIAL}"))) {
            continue;
        }
        let Ok(Archivo { cabecera, .. }) = Archivo::abrir(&ruta) else { continue };
        if cabecera.llave(&b.llave).is_err() {
            continue;
        }
        if entero {
            completos.push((cabecera.creado, ruta));
        } else {
            sobran.push(ruta);
        }
    }
    completos.sort_unstable();
    completos.reverse();
    let conservar = conservar.max(1) as usize - 1; // sin contar el nuevo
    sobran.extend(completos.into_iter().skip(conservar).map(|(_, ruta)| ruta));
    sobran.iter().filter(|ruta| borrar(ruta).is_ok()).count() as i64
}

/// Deja en `dir`, donde no hay datos, la base de un respaldo. Lo comprueba completo antes de escribir.
pub fn restaurar(archivo: &Path, dir: &Path, con: Entrada<'_>, testigo: &dyn Testigo) -> Resultado<Boveda> {
    if base::existe(dir) {
        return Err(Error::YaExiste);
    }
    let abierto = Archivo::abrir(archivo)?;
    let boveda = abierto.cabecera.cuenta.abrir(con)?;
    let llave = abierto.cabecera.llave(&boveda).map_err(|_| DANADO)?;
    let mut principio = vec![];
    abierto.descifrar(&llave, |trozo| {
        if principio.is_empty() {
            principio.extend(trozo.iter().take(100));
        }
        Ok(())
    })?;
    esquema::version_de(&principio, MIGRACIONES.len())?;

    let candado = base::estrenar(dir)?;
    let armada = dir.join(RESTAURADA);
    let puesta = (|| {
        let mut salida = File::create(&armada)?;
        solo_mio(&armada, 0o600)?;
        paso("restaurar: archivo vacío")?;
        Archivo::abrir(archivo)?.descifrar(&llave, |trozo| Ok(salida.write_all(trozo)?))?;
        drop(salida);
        paso("restaurar: base escrita")?;
        revisar(&armada, &boveda)?;
        base::instalar(dir, &armada, &boveda, testigo)
    })();
    if puesta.is_err() {
        borrar(&armada)?;
    }
    let renovado = puesta?;
    let b = Boveda::abrir_con(dir, con, candado, MIGRACIONES)?;
    b.registrar(Accion::Restaurar, "", if renovado { &[] } else { &[("testigo", 0)] })?;
    Ok(b)
}

/// Cómo van los respaldos de una base.
pub struct Situacion {
    /// Milisegundos UTC del último que salió bien.
    pub ultimo: Option<i64>,
    /// Hay cambios que no están en ningún respaldo.
    pub falta: bool,
    /// El último intento falló.
    pub fallo: bool,
}

impl Situacion {
    fn reciente(&self) -> bool {
        self.ultimo.is_some_and(|t| jiff::Timestamp::now().as_millisecond() - t < RECIENTE)
    }

    /// Conviene avisarle a la persona.
    pub fn urge(&self) -> bool {
        self.falta && (self.fallo || !self.reciente())
    }
}

pub fn situacion(b: &Boveda) -> Resultado<Situacion> {
    let ultimo = |accion: Accion| -> Resultado<(i64, Option<i64>)> {
        let consulta = "SELECT id, momento FROM evento WHERE accion = ? ORDER BY id DESC LIMIT 1";
        let fila = b.con.query_row(consulta, [accion.codigo()], |f| Ok((f.get(0)?, f.get(1)?)));
        Ok(fila.optional()?.unwrap_or_default())
    };
    let ((id, momento), (error, _)) = (ultimo(Accion::Respaldar)?, ultimo(Accion::RespaldoFallido)?);
    let codigos = cambios().map(|c| format!("'{c}'")).collect::<Vec<_>>().join(",");
    let consulta = format!("SELECT EXISTS (SELECT 1 FROM evento WHERE id > ? AND accion IN ({codigos}))");
    let falta = b.con.query_row(&consulta, [id], |f| f.get(0))?;
    Ok(Situacion { ultimo: momento, falta, fallo: error > id })
}

/// El respaldo que se hace solo: `cerrando` la app, o al bloquearla. `true` si hizo uno. Si falla queda en
/// la bitácora, y `Situacion::urge` lo dirá la próxima vez.
pub fn automatico(b: &Boveda, cerrando: bool) -> Resultado<bool> {
    let ajustes = b.ajustes()?;
    let Some(carpeta) = ajustes.carpeta.filter(|_| ajustes.automatico) else { return Ok(false) };
    let s = situacion(b)?;
    if !s.falta || !cerrando && s.reciente() {
        return Ok(false);
    }
    match crear(b, Path::new(&carpeta), ajustes.conservar) {
        Ok(_) => Ok(true),
        Err(e) => {
            b.registrar(Accion::RespaldoFallido, "", &[])?;
            Err(e)
        }
    }
}

#[cfg(test)]
mod tests {
    use rusqlite::types::Value;

    use super::*;
    use crate::bitacora::Estado;
    use crate::perfil::Ajustes;
    use crate::pruebas::{
        BARATO, CLAVE, INICIO, KIT, NOTA, OTRA, abre, archivos, codigo, con_todo, contiene, crear as nueva,
        escribir_nota, llena, mudo, nada_legible, nota_de, revisar_notas,
    };

    fn restaurar(archivo: &Path, dir: &Path, con: Entrada<'_>) -> Resultado<Boveda> {
        super::restaurar(archivo, dir, con, &mudo())
    }

    /// Todo lo que hay en la base: esquema y renglones de cada tabla, menos los eventos después de `hasta`.
    fn volcado(b: &Boveda, hasta: i64) -> Vec<String> {
        let mut consulta = b.con.prepare("SELECT name, sql FROM sqlite_schema ORDER BY name").unwrap();
        let esquema: Vec<(String, Option<String>)> = consulta
            .query_map([], |f| Ok((f.get(0)?, f.get(1)?)))
            .unwrap()
            .collect::<Result<_, _>>()
            .unwrap();
        let mut out = vec![];
        for (nombre, sql) in esquema {
            if sql.as_deref().is_some_and(|s| s.starts_with("CREATE TABLE")) {
                let filtro = if nombre == "evento" { format!("WHERE id <= {hasta}") } else { String::new() };
                let mut tabla =
                    b.con.prepare(&format!("SELECT * FROM {nombre} {filtro} ORDER BY 1, 2")).unwrap();
                let n = tabla.column_count();
                let filas = tabla
                    .query_map([], |f| (0..n).map(|i| f.get::<_, Value>(i)).collect::<Result<Vec<_>, _>>());
                out.extend(filas.unwrap().map(|f| format!("{nombre} {:?}", f.unwrap())));
            }
            out.push(format!("{nombre} {sql:?}"));
        }
        out
    }

    fn respaldos(carpeta: &Path) -> Vec<String> {
        let mut nombres: Vec<_> = archivos(carpeta).into_iter().map(|(n, _)| n).collect();
        nombres.sort_unstable();
        nombres
    }

    #[test]
    fn un_respaldo_se_restaura_identico_y_con_la_bitacora_verificada() {
        for con in [Entrada::Clave(CLAVE), Entrada::Kit(&KIT)] {
            let (dir, usb, otro) =
                (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
            let (b, p) = llena(dir.path());
            let antes = volcado(&b, i64::MAX);
            let ruta = crear(&b, usb.path(), 5).unwrap();
            assert_eq!(ruta.extension().unwrap(), EXTENSION);
            // La carpeta puede no existir todavía.
            let r = restaurar(&ruta, &otro.path().join("datos"), con).unwrap();
            assert_eq!(volcado(&r, 5), antes);
            assert_eq!(
                r.verificar_bitacora().unwrap(),
                Estado::Integra(8),
                "más entrar, restaurar y verificar"
            );
            assert_eq!(nota_de(&r, &p.uid), NOTA);
            assert_eq!(r.identidad().unwrap().publica, b.identidad().unwrap().publica);
            drop(r);
            assert_eq!(respaldos(&otro.path().join("datos")).len(), if cfg!(windows) { 2 } else { 3 });
        }
    }

    #[test]
    fn un_respaldo_conserva_notas_firmas_anexos_borradores_y_plantillas() {
        let (dir, usb, otro) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        let expediente = con_todo(&b, &p);
        let hasta = b.eventos(&Default::default(), 1).unwrap()[0].id;
        let antes = volcado(&b, hasta);
        let ruta = crear(&b, usb.path(), 5).unwrap();
        nada_legible(usb.path());
        let r = restaurar(&ruta, otro.path(), Entrada::Clave(CLAVE)).unwrap();
        assert_eq!(volcado(&r, hasta), antes);
        revisar_notas(&r, &expediente);
        nada_legible(otro.path());
    }

    #[test]
    fn el_respaldo_es_ilegible_tambien_los_horarios() {
        let (dir, usb) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        crear(&b, usb.path(), 5).unwrap();
        nada_legible(usb.path());
        nada_legible(dir.path());
        let horario = &INICIO.to_be_bytes()[4..];
        let trae = |dir: &Path, dato: &[u8]| archivos(dir).iter().any(|(_, bytes)| contiene(bytes, dato));
        for dato in [horario, p.uid.as_bytes(), b"CREATE TABLE", b"agenda.alta"] {
            assert!(trae(dir.path(), dato) && !trae(usb.path(), dato));
        }
        // La copia sin cifrar por fuera no se queda en ningún lado.
        assert!(!dir.path().join(COPIA).exists());
        assert_eq!(respaldos(usb.path()).len(), 1);
    }

    #[test]
    fn varios_trozos_van_y_vuelven() {
        let (dir, usb, otro) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        let larga = "ñandú ".repeat(60_000);
        escribir_nota(&b, &b.ver_paciente(&p.uid).unwrap()[0].uid, &larga).unwrap();
        let ruta = crear(&b, usb.path(), 5).unwrap();
        assert!(fs::metadata(&ruta).unwrap().len() > 3 * TROZO as u64);
        let r = restaurar(&ruta, otro.path(), Entrada::Clave(CLAVE)).unwrap();
        assert!(nota_de(&r, &p.uid) == larga);
        // Cambiar un byte del último trozo, después de muchos buenos, no deja nada a medias.
        let vacia = tempfile::tempdir().unwrap();
        let bueno = fs::read(&ruta).unwrap();
        let mut cambiado = bueno.clone();
        *cambiado.last_mut().unwrap() ^= 1;
        // Tampoco cortarlo justo entre dos trozos, donde todo lo que queda está bien cifrado.
        let inicio = Archivo::abrir(&ruta).unwrap().prefijo.len() + CABECERA_FLUJO;
        let cortado = bueno[..inicio + 2 * (TROZO + ETIQUETA_FLUJO)].to_vec();
        for datos in [cambiado, cortado] {
            fs::write(&ruta, datos).unwrap();
            assert_eq!(codigo(restaurar(&ruta, vacia.path(), Entrada::Clave(CLAVE))), "respaldo_danado");
            assert!(archivos(vacia.path()).is_empty());
        }
    }

    #[test]
    fn un_archivo_cambiado_cortado_o_ajeno_no_toca_la_carpeta() {
        let (dir, usb, vacia) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, _) = llena(dir.path());
        let bueno = fs::read(crear(&b, usb.path(), 5).unwrap()).unwrap();
        let ruta = usb.path().join("alterado");
        let con = |datos: &[u8]| {
            fs::write(&ruta, datos).unwrap();
            let error = codigo(restaurar(&ruta, vacia.path(), Entrada::Kit(&KIT)));
            assert!(archivos(vacia.path()).is_empty());
            error
        };
        let cambiado = |i: usize| {
            let mut datos = bueno.clone();
            datos[i] ^= 1;
            datos
        };
        let largo = u32::from_le_bytes(bueno[16..20].try_into().unwrap()) as usize;
        let flujo = 20 + largo;
        assert_eq!(con(b""), "respaldo_formato");
        assert_eq!(con(&bueno[..19]), "respaldo_formato");
        assert_eq!(con(&bueno[..flujo - 1]), "respaldo_formato");
        for i in 0..15 {
            assert_eq!(con(&cambiado(i)), "respaldo_formato");
        }
        assert_eq!(con(&cambiado(15)), "respaldo_version");
        assert_eq!(con(&cambiado(19)), "respaldo_formato", "una cabecera de 16 MB");
        assert_eq!(con(&cambiado(20)), "respaldo_formato");
        for corte in [flujo, flujo + 10, flujo + CABECERA_FLUJO, bueno.len() - 1] {
            assert_eq!(con(&bueno[..corte]), "respaldo_danado", "cortado en {corte}");
        }
        assert_eq!(con(&[&bueno[..], b"x"].concat()), "respaldo_danado");
        for i in [flujo, flujo + CABECERA_FLUJO, bueno.len() - 1] {
            assert_eq!(con(&cambiado(i)), "respaldo_danado");
        }
        // Cada dato de la cabecera está atado a los sobres o al flujo.
        let texto = str::from_utf8(&bueno[20..flujo]).unwrap();
        let mut json: serde_json::Value = serde_json::from_str(texto).unwrap();
        json["creado"] = 5.into();
        let otra = json.to_string();
        let armado =
            [&bueno[..16], &(otra.len() as u32).to_le_bytes(), otra.as_bytes(), &bueno[flujo..]].concat();
        assert_eq!(con(&armado), "respaldo_danado");
        fs::write(&ruta, &bueno).unwrap();
        restaurar(&ruta, vacia.path(), Entrada::Kit(&KIT)).expect("sin tocarlo, sí");
    }

    /// Cifra `base` como si fuera un respaldo de `b`.
    fn con_base(b: &Boveda, base: &[u8], ruta: &Path) {
        cifrar(b, base, i64::MAX, &mut File::create(ruta).unwrap()).unwrap();
    }

    #[test]
    fn lo_de_adentro_tambien_se_revisa() {
        let (dir, usb, vacia) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let b = nueva(dir.path()).unwrap();
        let (copia, ruta) = (usb.path().join("copia"), usb.path().join("armado"));
        esquema::copiar(&b.con, &copia).unwrap();
        let buena = fs::read(&copia).unwrap();
        let con = |base: &[u8]| {
            con_base(&b, base, &ruta);
            let error = codigo(restaurar(&ruta, vacia.path(), Entrada::Clave(CLAVE)));
            assert!(!base::existe(vacia.path()) && !vacia.path().join(RESTAURADA).exists());
            error
        };
        assert_eq!(con(b"no es una base"), "base_ajena");
        let mut mas_nueva = buena.clone();
        mas_nueva[60..64].copy_from_slice(&99u32.to_be_bytes());
        assert_eq!(con(&mas_nueva), "mas_nueva");
        // Una página estropeada antes de respaldar.
        let mut rota = buena.clone();
        let mitad = rota.len() / 2 / 4096 * 4096;
        rota[mitad..mitad + 4096].fill(0xaa);
        assert!(["base", "respaldo_danado"].contains(&con(&rota)));
        // Una base sana de otra bóveda.
        let otra = tempfile::tempdir().unwrap();
        esquema::copiar(&nueva(otra.path()).unwrap().con, &copia).unwrap();
        assert_eq!(con(&fs::read(&copia).unwrap()), "respaldo_danado");
    }

    #[test]
    fn solo_restaura_donde_no_hay_datos_y_con_la_clave_de_entonces() {
        let (dir, usb, vacia) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, p) = llena(dir.path());
        let viejo = crear(&b, usb.path(), 5).unwrap();
        assert_eq!(codigo(restaurar(&viejo, dir.path(), Entrada::Clave(CLAVE))), "ya_existe");
        b.cambiar_con(Entrada::Clave(CLAVE), Some(OTRA), Some(&[9; 32]), BARATO).unwrap();
        let nuevo = crear(&b, usb.path(), 5).unwrap();
        assert_eq!(codigo(restaurar(&nuevo, vacia.path(), Entrada::Clave(CLAVE))), "autenticacion");
        assert_eq!(codigo(restaurar(&viejo, vacia.path(), Entrada::Clave(OTRA))), "autenticacion");
        assert_eq!(codigo(restaurar(&viejo, vacia.path(), Entrada::Kit(&[9; 32]))), "autenticacion");
        assert!(archivos(vacia.path()).is_empty());
        assert_eq!(nota_de(&restaurar(&viejo, vacia.path(), Entrada::Kit(&KIT)).unwrap(), &p.uid), NOTA);
        assert_eq!(codigo(restaurar(&viejo, vacia.path(), Entrada::Kit(&KIT))), "ya_existe");
        assert_eq!(
            codigo(restaurar(Path::new("/no/hay"), &vacia.path().join("x"), Entrada::Kit(&KIT))),
            "archivo"
        );
    }

    #[test]
    fn conserva_los_ultimos_y_no_toca_nada_ajeno() {
        let (dir, usb, otra) =
            (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let (b, ajena) = (nueva(dir.path()).unwrap(), nueva(otra.path()).unwrap());
        let de_otra = crear(&ajena, usb.path(), 1).unwrap();
        let mios = [(); 3].map(|()| crear(&b, usb.path(), 3).unwrap());
        // Ajenos con nombre de respaldo, uno propio renombrado, una carpeta y uno a medias.
        let falso = usb.path().join(format!("notas.{EXTENSION}"));
        fs::write(&falso, "no es un respaldo").unwrap();
        let cambiado = usb.path().join("respaldo.zip");
        fs::copy(&mios[0], &cambiado).unwrap();
        let carpeta = usb.path().join(format!("carpeta.{EXTENSION}"));
        fs::create_dir(&carpeta).unwrap();
        let a_medias = usb.path().join(format!("viejo.{EXTENSION}{PARCIAL}"));
        fs::copy(&mios[0], &a_medias).unwrap();
        assert!(mios.iter().all(|r| r.exists()));

        let ultimo = crear(&b, usb.path(), 2).unwrap();
        assert!(ultimo.exists() && mios[2].exists());
        assert!(!mios[0].exists() && !mios[1].exists() && !a_medias.exists());
        assert!(de_otra.exists() && falso.exists() && cambiado.exists() && carpeta.exists());
        assert_eq!(b.eventos(&Default::default(), 1).unwrap()[0].datos, r#"{"borrados":3}"#);

        // Aunque el reloj se haya atrasado, el recién hecho no se borra.
        con_base(&b, b"", &usb.path().join(format!("del futuro.{EXTENSION}")));
        let solo = crear(&b, usb.path(), 0).unwrap();
        assert!(solo.exists() && !ultimo.exists() && de_otra.exists());
    }

    #[test]
    fn sin_la_carpeta_no_se_crea_y_queda_pendiente() {
        let (dir, usb) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let b = nueva(dir.path()).unwrap();
        assert!(!automatico(&b, true).unwrap(), "sin carpeta elegida no hace nada");
        assert!(situacion(&b).unwrap().urge());

        let lejos = usb.path().join("desconectada");
        let ajustes = |carpeta: &Path, automatico| Ajustes {
            carpeta: Some(carpeta.to_str().unwrap().into()),
            automatico,
            ..Ajustes::default()
        };
        b.guardar_ajustes(&ajustes(&lejos, true)).unwrap();
        assert_eq!(codigo(automatico(&b, true)), "sin_carpeta");
        assert!(!lejos.exists());
        let s = situacion(&b).unwrap();
        assert!(s.fallo && s.falta && s.urge() && s.ultimo.is_none());

        fs::create_dir(&lejos).unwrap();
        assert!(automatico(&b, true).unwrap(), "ya volvió");
        let s = situacion(&b).unwrap();
        assert!(!s.fallo && !s.falta && !s.urge() && s.ultimo.is_some());
        assert!(!automatico(&b, true).unwrap(), "sin cambios no repite");
        b.registrar(Accion::PacienteVer, "", &[]).unwrap();
        assert!(!situacion(&b).unwrap().falta, "ver no es un cambio");
        b.guardar_ajustes(&ajustes(&lejos, true)).unwrap();
        assert!(!situacion(&b).unwrap().urge(), "hay uno de hace un momento");
        assert!(!automatico(&b, false).unwrap(), "al bloquear espera un día");
        assert!(automatico(&b, true).unwrap(), "al cerrar no");
        assert_eq!(respaldos(&lejos).len(), 2);

        b.guardar_ajustes(&ajustes(&lejos, false)).unwrap();
        assert!(!automatico(&b, true).unwrap(), "apagado");
        assert_eq!(
            codigo(crear(&b, &dir.path().join("candado"), 3)),
            "sin_carpeta",
            "un archivo no es carpeta"
        );
    }

    #[cfg(unix)]
    #[test]
    fn si_no_se_puede_escribir_no_queda_nada_a_medias() {
        let (dir, usb) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let b = nueva(dir.path()).unwrap();
        solo_mio(usb.path(), 0o500).unwrap();
        let hecho = crear(&b, usb.path(), 3);
        solo_mio(usb.path(), 0o700).unwrap();
        // Con privilegios de administrador (algunos contenedores) sí se puede escribir.
        if hecho.is_err() {
            assert_eq!(codigo(hecho), "archivo");
            assert!(respaldos(usb.path()).is_empty() && !dir.path().join(COPIA).exists());
        }
        assert_eq!(abre(dir.path(), CLAVE).unwrap_err().codigo(), "en_uso");
    }
}
