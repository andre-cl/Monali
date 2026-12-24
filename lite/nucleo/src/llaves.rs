//! Derivación de llaves, igual que `backend/apps/crypto/keys.py` (`spec/crypto-vectors.json`).

use std::fmt;

use serde::{Deserialize, Serialize};
use unicode_normalization::UnicodeNormalization;
use zeroize::Zeroizing;

use crate::sodio::{self, Llave, SAL};
use crate::{Error, Resultado};

const ENVOLVER: &str = "monali:wrap:v1";

/// Costo de Argon2id: los mismos valores por omisión que Monali (3 pasadas, 64 MiB).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Costo {
    pub ops: u32,
    pub mem: u32,
}

pub const COSTO: Costo = Costo { ops: 3, mem: 64 * 1024 * 1024 };

pub fn nueva() -> Zeroizing<Llave> {
    Zeroizing::new(sodio::azar())
}

pub fn sal() -> [u8; SAL] {
    sodio::azar()
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|x| format!("{x:02x}")).collect()
}

/// Identificador UUID v4.
pub fn uid() -> String {
    let mut b: [u8; 16] = sodio::azar();
    b[6] = b[6] & 0x0f | 0x40;
    b[8] = b[8] & 0x3f | 0x80;
    let h = hex(&b);
    format!("{}-{}-{}-{}-{}", &h[..8], &h[8..12], &h[12..16], &h[16..20], &h[20..])
}

/// Un UUID en su forma canónica (minúsculas y guiones), la que entra en los contextos y en las
/// firmas. Uno que llega en un archivo no puede traer otra cosa, como `:` o una ruta.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(try_from = "String", into = "String")]
pub struct Uid(String);

impl Uid {
    pub fn nuevo() -> Self {
        Self(uid())
    }

    pub fn leer(texto: &str) -> Option<Self> {
        let forma = |(i, c)| match i {
            8 | 13 | 18 | 23 => c == b'-',
            _ => matches!(c, b'0'..=b'9' | b'a'..=b'f'),
        };
        (texto.len() == 36 && texto.bytes().enumerate().all(forma)).then(|| Self(texto.to_owned()))
    }

    /// Sin guiones, como va en los key_id.
    pub fn hex(&self) -> String {
        self.0.replace('-', "")
    }
}

impl fmt::Display for Uid {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl TryFrom<String> for Uid {
    type Error = &'static str;

    fn try_from(texto: String) -> Result<Self, Self::Error> {
        Self::leer(&texto).ok_or("uid")
    }
}

impl From<Uid> for String {
    fn from(uid: Uid) -> Self {
        uid.0
    }
}

/// Una llave por uso, sacada de otra con su etiqueta (BLAKE2b-256 con llave).
pub(crate) fn subllave(llave: &Llave, etiqueta: &str) -> Zeroizing<Llave> {
    Zeroizing::new(sodio::blake2b(etiqueta.as_bytes(), llave))
}

pub(crate) fn maestra(clave: &str, sal: &[u8; SAL], costo: Costo) -> Resultado<Zeroizing<Llave>> {
    // NFC: la misma contraseña tecleada en distintos sistemas produce los mismos bytes.
    let clave = Zeroizing::new(clave.nfc().collect::<String>());
    sodio::argon2id(clave.as_bytes(), sal, costo.ops.into(), costo.mem as usize)
        .map(Zeroizing::new)
        .ok_or(Error::Cripto("kdf"))
}

/// La llave que envuelve a las demás, derivada de la contraseña. Nunca se guarda.
pub fn de_clave(clave: &str, sal: &[u8; SAL], costo: Costo) -> Resultado<Zeroizing<Llave>> {
    Ok(subllave(&*maestra(clave, sal, costo)?, ENVOLVER))
}

#[cfg(test)]
mod tests {
    use super::*;

    use crate::pruebas::{cripto, fija, lista, texto};

    #[test]
    fn deriva_lo_mismo_que_python_y_typescript() {
        for caso in lista(&cripto()["kdf"]) {
            let (sal, clave) = (fija(&caso["salt"]), texto(&caso["password"]));
            let costo = Costo {
                ops: caso["ops"].as_u64().unwrap() as u32,
                mem: caso["mem"].as_u64().unwrap() as u32,
            };
            let maestra = maestra(clave, &sal, costo).unwrap();
            assert_eq!(*maestra, fija(&caso["master"]));
            assert_eq!(*de_clave(clave, &sal, costo).unwrap(), fija(&caso["wrap_key"]));
            // Lite no entra a ningún servidor; la etiqueta solo comprueba que `subllave` separa usos.
            assert_eq!(*subllave(&maestra, "monali:auth:v1"), fija(&caso["access_key"]));
        }
    }

    #[test]
    fn un_costo_que_libsodium_no_acepta_es_un_error() {
        let error = de_clave("clave", &[0; SAL], Costo { ops: 0, mem: 0 }).unwrap_err();
        assert_eq!(error.codigo(), "kdf");
    }

    #[test]
    fn solo_acepta_uid_en_su_forma_canonica() {
        let bueno = uid();
        assert_eq!(Uid::leer(&bueno).unwrap().to_string(), bueno);
        let (mayus, corto) = (bueno.to_uppercase(), &bueno[1..]);
        let sin_guiones = Uid::leer(&bueno).unwrap().hex();
        assert_eq!(sin_guiones, bueno.replace('-', ""));
        for malo in ["", "../../etc/passwd", &mayus, corto, &sin_guiones, &bueno.replace('-', "0")] {
            assert!(Uid::leer(malo).is_none(), "{malo}");
        }
        assert_ne!(Uid::nuevo(), Uid::nuevo());
    }

    #[test]
    fn uid_tiene_forma_de_uuid_v4() {
        let u = uid();
        assert_eq!((u.len(), &u[14..15]), (36, "4"));
        assert_ne!(u, uid());
    }
}
