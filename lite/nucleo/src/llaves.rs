//! Derivación de llaves, igual que `backend/apps/crypto/keys.py` (`spec/crypto-vectors.json`).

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

/// Identificador UUID v4.
pub fn uid() -> String {
    let mut b: [u8; 16] = sodio::azar();
    b[6] = b[6] & 0x0f | 0x40;
    b[8] = b[8] & 0x3f | 0x80;
    let h: String = b.iter().map(|x| format!("{x:02x}")).collect();
    format!("{}-{}-{}-{}-{}", &h[..8], &h[8..12], &h[12..16], &h[16..20], &h[20..])
}

fn maestra(clave: &str, sal: &[u8; SAL], costo: Costo) -> Resultado<Zeroizing<Llave>> {
    // NFC: la misma contraseña tecleada en distintos sistemas produce los mismos bytes.
    let clave = Zeroizing::new(clave.nfc().collect::<String>());
    sodio::argon2id(clave.as_bytes(), sal, costo.ops.into(), costo.mem as usize)
        .map(Zeroizing::new)
        .ok_or(Error::Cripto("kdf"))
}

/// La llave que envuelve a las demás, derivada de la contraseña. Nunca se guarda.
pub fn de_clave(clave: &str, sal: &[u8; SAL], costo: Costo) -> Resultado<Zeroizing<Llave>> {
    Ok(Zeroizing::new(sodio::blake2b(ENVOLVER.as_bytes(), &*maestra(clave, sal, costo)?)))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hex(b: &[u8]) -> String {
        b.iter().map(|x| format!("{x:02x}")).collect()
    }

    #[test]
    fn deriva_lo_mismo_que_python_y_typescript() {
        let v: serde_json::Value =
            serde_json::from_str(include_str!("../../../spec/crypto-vectors.json")).unwrap();
        for caso in v["kdf"].as_array().unwrap() {
            let texto = caso["salt"].as_str().unwrap();
            let sal: [u8; SAL] =
                std::array::from_fn(|i| u8::from_str_radix(&texto[i * 2..i * 2 + 2], 16).unwrap());
            let costo = Costo {
                ops: caso["ops"].as_u64().unwrap() as u32,
                mem: caso["mem"].as_u64().unwrap() as u32,
            };
            let clave = caso["password"].as_str().unwrap();
            assert_eq!(hex(&*maestra(clave, &sal, costo).unwrap()), caso["master"].as_str().unwrap());
            assert_eq!(hex(&*de_clave(clave, &sal, costo).unwrap()), caso["wrap_key"].as_str().unwrap());
        }
    }

    #[test]
    fn uid_tiene_forma_de_uuid_v4() {
        let u = uid();
        assert_eq!((u.len(), &u[14..15]), (36, "4"));
        assert_ne!(u, uid());
    }
}
