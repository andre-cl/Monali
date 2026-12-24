//! Lo que comparten las pruebas: los vectores de `spec/`, sus formatos y una bóveda sintética.

use std::cell::{Cell, RefCell};
use std::path::{Path, PathBuf};

use base64::prelude::*;
use serde_json::Value;

use crate::Resultado;
use crate::base::{Boveda, Cita, Entrada, Paciente};
use crate::esquema::MIGRACIONES;
use crate::llaves::{self, Costo};
use crate::perfil::Perfil;
use crate::testigo::{Apunte, Testigo};

pub const CLAVE: &str = "girasol tranvía cuaderno lluvia 41";
pub const OTRA: &str = "77 pingüinos leen bajo un alero";
pub const KIT: [u8; 32] = [7; 32];
pub const BARATO: Costo = Costo { ops: 1, mem: 8192 };
pub const NOTA: &str = "Duró **50** minutos: pingüino, acción, 😀. Refiere insomnio";
/// Un horario que no se confunde con otra cosa al buscarlo en un archivo.
pub const INICIO: i64 = 0x6a5b_4c3d;

type Gancho = Box<dyn FnMut(&'static str) -> Resultado<()>>;

thread_local! {
    static GANCHO: RefCell<Option<Gancho>> = const { RefCell::new(None) };
}

/// Lo que llama el programa en cada paso donde un corte importa.
pub fn paso(nombre: &'static str) -> Resultado<()> {
    // Se quita mientras corre: el gancho también usa el programa.
    let Some(mut gancho) = GANCHO.take() else { return Ok(()) };
    let sigue = gancho(nombre);
    GANCHO.set(Some(gancho));
    sigue
}

/// Corre `trabajo` con un gancho en cada paso.
pub fn en_cada_paso<T>(
    gancho: impl FnMut(&'static str) -> Resultado<()> + 'static,
    trabajo: impl FnOnce() -> T,
) -> T {
    GANCHO.set(Some(Box::new(gancho)));
    let valor = trabajo();
    GANCHO.set(None);
    valor
}

pub fn perfil() -> Perfil {
    Perfil {
        nombre: "Mariana Sintética".into(),
        cedula: "7654321".into(),
        consultorio: "Consultorio Jacaranda".into(),
        zona: "America/Mexico_City".into(),
    }
}

pub fn paciente() -> Paciente {
    Paciente {
        uid: llaves::uid(),
        nombres: "Zoraida".into(),
        apellidos: "Ñúñez Prueba".into(),
        telefono: "5512345678".into(),
    }
}

pub fn crear(dir: &Path) -> Resultado<Boveda> {
    Boveda::crear_con(dir, CLAVE, &KIT, &perfil(), &mudo(), BARATO, MIGRACIONES)
}

/// Una bóveda con un paciente, su nota y una cita.
pub fn llena(dir: &Path) -> (Boveda, Paciente) {
    let (b, p) = (crear(dir).unwrap(), paciente());
    b.guardar_paciente(&p).unwrap();
    b.guardar_nota(&p.uid, NOTA).unwrap();
    b.agendar(&Cita { paciente: p.uid.clone(), inicio: INICIO, fin: INICIO + 3000 }).unwrap();
    (b, p)
}

/// Un llavero de mentira en una carpeta: ninguna prueba toca el de este equipo.
pub struct Llavero {
    dir: PathBuf,
    pub lee: Cell<bool>,
    pub escribe: Cell<bool>,
}

impl Llavero {
    pub fn en(raiz: &Path) -> Self {
        Self { dir: raiz.join("llavero"), lee: Cell::new(true), escribe: Cell::new(true) }
    }

    /// El nombre del único apunte.
    pub fn nombre(&self) -> Option<String> {
        let mut apuntes: Vec<_> = std::fs::read_dir(&self.dir).ok()?.collect();
        assert!(apuntes.len() < 2, "una entrada por cuenta");
        Some(apuntes.pop()?.unwrap().file_name().into_string().unwrap())
    }

    pub fn renglon(&self) -> Option<String> {
        std::fs::read_to_string(self.dir.join(self.nombre()?)).ok()
    }

    /// Cambia el apunte a mano, o lo borra.
    pub fn poner(&self, renglon: Option<&str>) {
        let ruta = self.dir.join(self.nombre().unwrap());
        match renglon {
            Some(renglon) => std::fs::write(ruta, renglon).unwrap(),
            None => std::fs::remove_file(ruta).unwrap(),
        }
    }
}

/// Uno que nunca contesta, para lo que no trata del testigo.
pub fn mudo() -> Llavero {
    Llavero { dir: PathBuf::new(), lee: Cell::new(false), escribe: Cell::new(false) }
}

impl Testigo for Llavero {
    fn leer(&self, nombre: &str) -> Apunte {
        match std::fs::read_to_string(self.dir.join(nombre)) {
            _ if !self.lee.get() => Apunte::NoSeSabe,
            Ok(renglon) => Apunte::Hay(renglon),
            Err(_) => Apunte::NoHay,
        }
    }

    fn escribir(&self, nombre: &str, renglon: &str) -> bool {
        if !self.escribe.get() {
            return false;
        }
        std::fs::create_dir_all(&self.dir).unwrap();
        std::fs::write(self.dir.join(nombre), renglon).is_ok()
    }
}

pub fn abre(dir: &Path, clave: &str) -> Resultado<Boveda> {
    Boveda::abrir(dir, Entrada::Clave(clave))
}

/// Todos los archivos de la carpeta, con lo que traen.
pub fn archivos(dir: &Path) -> Vec<(String, Vec<u8>)> {
    let mut out = vec![];
    for archivo in std::fs::read_dir(dir).unwrap() {
        let ruta = archivo.unwrap().path();
        let nombre = ruta.file_name().unwrap().to_string_lossy().into_owned();
        // Windows no deja leerlos mientras están bloqueados: uno va vacío y el otro es el índice del WAL.
        if cfg!(windows) && (nombre == "candado" || nombre.ends_with("-shm")) {
            continue;
        }
        out.push((nombre, std::fs::read(ruta).unwrap()));
    }
    out
}

pub fn contiene(bytes: &[u8], buscado: &[u8]) -> bool {
    bytes.windows(buscado.len()).any(|v| v == buscado)
}

/// Ningún archivo de la carpeta trae la contraseña, el kit, el perfil, un nombre ni texto clínico.
pub fn nada_legible(dir: &Path) {
    let (kit, p, yo) = (crate::recuperacion::texto(&KIT), paciente(), perfil());
    let sin_guiones = kit.replace('-', "");
    let mut secretos: Vec<&[u8]> = vec![&KIT];
    for texto in [
        CLAVE,
        OTRA,
        &kit,
        &sin_guiones,
        &yo.nombre,
        "Mariana",
        &yo.cedula,
        &yo.consultorio,
        "Jacaranda",
        "Mexico_City",
        &p.nombres,
        &p.apellidos,
        &p.telefono,
        "insomnio",
    ] {
        secretos.push(texto.as_bytes());
    }
    for (nombre, bytes) in archivos(dir) {
        for secreto in &secretos {
            assert!(!contiene(&bytes, secreto), "{nombre}: {}", String::from_utf8_lossy(secreto));
        }
    }
}

pub fn cripto() -> Value {
    serde_json::from_str(include_str!("../../../spec/crypto-vectors.json")).unwrap()
}

pub fn expediente() -> Value {
    serde_json::from_str(include_str!("../../../spec/record-client-vectors.json")).unwrap()
}

pub fn texto(v: &Value) -> &str {
    v.as_str().unwrap()
}

pub fn hex(v: &Value) -> Vec<u8> {
    let s = texto(v);
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
}

pub fn b64(v: &Value) -> Vec<u8> {
    BASE64_URL_SAFE_NO_PAD.decode(texto(v)).unwrap()
}

pub fn fija<const N: usize>(v: &Value) -> [u8; N] {
    hex(v).try_into().unwrap()
}

pub fn lista(v: &Value) -> &Vec<Value> {
    let l = v.as_array().unwrap();
    assert!(!l.is_empty());
    l
}

/// Falla si `v` trae algo que ninguna prueba de Rust mira: hay que cubrirlo y agregarlo aquí.
fn solo(v: &Value, conocidas: &str) {
    let mut esperadas: Vec<_> = conocidas.split(' ').collect();
    esperadas.sort_unstable();
    let mut claves: Vec<_> = v.as_object().unwrap().keys().map(String::as_str).collect();
    claves.sort_unstable();
    assert_eq!(claves, esperadas);
}

#[test]
fn ninguna_seccion_de_los_vectores_de_cifrado_queda_sin_cubrir() {
    let v = cripto();
    solo(&v, "_comment version kdf aead signing recovery sealed errors");
    assert_eq!(v["version"], 1);
    for (seccion, claves) in [
        ("kdf", "password salt ops mem master access_key wrap_key"),
        ("aead", "key key_id nonce context plaintext envelope"),
        ("recovery", "key text qr verifier accepted_inputs"),
        ("sealed", "public_key secret_key key_id plaintext envelope"),
    ] {
        lista(&v[seccion]).iter().for_each(|caso| solo(caso, claves));
    }
    for firma in lista(&v["signing"]) {
        solo(
            firma,
            "private_key sign_public fingerprint possession_signature public_key_signature grant note \
             attachment note_v2",
        );
        solo(&firma["grant"], "key_id recipient envelope message signature");
        solo(&firma["note"], "record_uid note_uid rev envelope message signature");
        solo(&firma["attachment"], "record_uid note_uid attachment_uid meta content message signature");
        solo(&firma["note_v2"], "attachments message signature");
    }
    for error in lista(&v["errors"]) {
        solo(
            error,
            match texto(&error["op"]) {
                "decrypt" => "op key context envelope code",
                _ => "op public_key secret_key envelope code",
            },
        );
    }
}

#[test]
fn ninguna_seccion_de_los_vectores_del_expediente_queda_sin_cubrir() {
    let v = expediente();
    solo(
        &v,
        "_comment key key_id record_uid section note addendum task attachment note_attachment \
         addendum_attachment result remote_result consent remote_consent check_note",
    );
    for (seccion, claves) in [
        ("section", "section version data sobre"),
        ("note", "note_uid rev data sobre"),
        ("addendum", "note_uid uid text sobre"),
        ("task", "uid rev sobre text"),
        ("attachment", "uid meta_data meta content_plain content"),
        ("note_attachment", "uid note_uid addendum_uid parent content"),
        ("addendum_attachment", "uid note_uid addendum_uid parent content"),
        ("result", "uid data sobre prueba version_prueba con_alerta"),
        ("remote_result", "link_uid key_id public uid data sobre con_alerta"),
        ("consent", "uid template values text sha256 data sobre"),
        ("remote_consent", "link_uid key_id data uid sobre texto_sha256"),
        ("check_note", "definition cases"),
    ] {
        solo(&v[seccion], claves);
    }
    for caso in lista(&v["check_note"]["cases"]) {
        solo(
            caso,
            if caso.get("error").is_some() { "values complete error" } else { "values complete alerts" },
        );
    }
}
