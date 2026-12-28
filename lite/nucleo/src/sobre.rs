//! Sobre cifrado v1, byte a byte igual que `backend/apps/crypto/envelope.py` y
//! `frontend/src/crypto/envelope.ts`; lo comprueba `spec/crypto-vectors.json`.
//!
//! `versión(1) | alg(1) | len(key_id)(1) | key_id | nonce(24, solo alg 1) | texto cifrado`

use crate::sodio::{self, ETIQUETA, Llave, NONCE, SELLO};
use crate::{Error, Resultado};

const VERSION: u8 = 1;
const AEAD: u8 = 1;
const SELLADO: u8 = 2;

struct Sobre<'a> {
    alg: u8,
    cabecera: &'a [u8],
    cuerpo: &'a [u8],
}

fn key_id_valido(raw: &[u8]) -> bool {
    (1..256).contains(&raw.len()) && raw.iter().all(|c| (0x20..=0x7e).contains(c))
}

fn cabecera(alg: u8, key_id: &str) -> Vec<u8> {
    // Los key_id los arma el programa, nunca la persona: uno inválido es un error de código.
    assert!(key_id_valido(key_id.as_bytes()), "key_id: de 1 a 255 caracteres ASCII imprimibles");
    [&[VERSION, alg, key_id.len() as u8], key_id.as_bytes()].concat()
}

fn leer(datos: &[u8]) -> Resultado<Sobre<'_>> {
    let formato = Error::Cripto("formato");
    let [version, alg, largo, ..] = *datos else { return Err(formato) };
    if version != VERSION {
        return Err(Error::Cripto("version_desconocida"));
    }
    let minimo = match alg {
        AEAD => NONCE + ETIQUETA,
        SELLADO => SELLO,
        _ => return Err(Error::Cripto("algoritmo_desconocido")),
    };
    let fin = 3 + usize::from(largo);
    if datos.len() < fin + minimo || !key_id_valido(&datos[3..fin]) {
        return Err(formato);
    }
    Ok(Sobre { alg, cabecera: &datos[..fin], cuerpo: &datos[fin..] })
}

/// Qué llave abre este sobre.
pub fn key_id(datos: &[u8]) -> Resultado<String> {
    Ok(String::from_utf8_lossy(&leer(datos)?.cabecera[3..]).into_owned())
}

pub fn cifrar(llave: &Llave, key_id: &str, claro: &[u8], contexto: &str) -> Vec<u8> {
    cifrar_con(llave, key_id, claro, contexto, &sodio::azar())
}

/// Con el nonce dado: solo para comprobar los vectores fijos.
fn cifrar_con(llave: &Llave, key_id: &str, claro: &[u8], contexto: &str, nonce: &[u8; NONCE]) -> Vec<u8> {
    let cab = cabecera(AEAD, key_id);
    let aad = [&cab, contexto.as_bytes()].concat();
    let cifrado = sodio::aead_cifrar(llave, nonce, claro, &aad);
    [cab, nonce.to_vec(), cifrado].concat()
}

pub fn abrir(llave: &Llave, datos: &[u8], contexto: &str) -> Resultado<Vec<u8>> {
    let s = leer(datos)?;
    if s.alg != AEAD {
        return Err(Error::Cripto("algoritmo_incorrecto"));
    }
    let (nonce, cifrado) = s.cuerpo.split_first_chunk::<NONCE>().ok_or(Error::Cripto("formato"))?;
    let aad = [s.cabecera, contexto.as_bytes()].concat();
    sodio::aead_abrir(llave, nonce, cifrado, &aad).ok_or(Error::Cripto("autenticacion"))
}

pub fn sellar(publica: &Llave, key_id: &str, claro: &[u8]) -> Vec<u8> {
    let cab = cabecera(SELLADO, key_id);
    let dentro = [&cab, claro].concat();
    [cab, sodio::sellar(publica, &dentro)].concat()
}

pub fn abrir_sello(publica: &Llave, privada: &Llave, datos: &[u8]) -> Resultado<Vec<u8>> {
    let s = leer(datos)?;
    if s.alg != SELLADO {
        return Err(Error::Cripto("algoritmo_incorrecto"));
    }
    let autenticacion = || Error::Cripto("autenticacion");
    let dentro = sodio::abrir_sello(publica, privada, s.cuerpo).ok_or_else(autenticacion)?;
    // La cabecera va también dentro: así nadie cambia el key_id por fuera.
    Ok(dentro.strip_prefix(s.cabecera).ok_or_else(autenticacion)?.to_vec())
}

#[cfg(test)]
mod tests {
    use base64::prelude::*;
    use serde_json::Value;

    use super::*;

    fn vectores() -> Value {
        serde_json::from_str(include_str!("../../../spec/crypto-vectors.json")).unwrap()
    }

    fn hex(v: &Value) -> Vec<u8> {
        let s = v.as_str().unwrap();
        (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
    }

    fn b64(v: &Value) -> Vec<u8> {
        BASE64_URL_SAFE_NO_PAD.decode(v.as_str().unwrap()).unwrap()
    }

    fn fija<const N: usize>(v: &Value) -> [u8; N] {
        hex(v).try_into().unwrap()
    }

    fn lista(v: &Value, clave: &str) -> Vec<Value> {
        let l = v[clave].as_array().unwrap().clone();
        assert!(!l.is_empty());
        l
    }

    #[test]
    fn aead_da_los_mismos_bytes_que_python_y_typescript() {
        for v in lista(&vectores(), "aead") {
            let (llave, ctx) = (fija(&v["key"]), v["context"].as_str().unwrap());
            let (id, claro) = (v["key_id"].as_str().unwrap(), hex(&v["plaintext"]));
            let sobre = b64(&v["envelope"]);
            assert_eq!(cifrar_con(&llave, id, &claro, ctx, &fija(&v["nonce"])), sobre);
            assert_eq!(abrir(&llave, &sobre, ctx).unwrap(), claro);
            assert_eq!(key_id(&sobre).unwrap(), id);
        }
    }

    #[test]
    fn abre_los_sellos_de_los_vectores_y_los_propios() {
        for v in lista(&vectores(), "sealed") {
            let (publica, privada) = (fija(&v["public_key"]), fija(&v["secret_key"]));
            let claro = hex(&v["plaintext"]);
            assert_eq!(abrir_sello(&publica, &privada, &b64(&v["envelope"])).unwrap(), claro);
            let mio = sellar(&publica, v["key_id"].as_str().unwrap(), &claro);
            assert_eq!(abrir_sello(&publica, &privada, &mio).unwrap(), claro);
        }
    }

    #[test]
    fn los_errores_llevan_el_mismo_codigo() {
        for v in lista(&vectores(), "errors") {
            let (sobre, codigo) = (b64(&v["envelope"]), v["code"].as_str().unwrap());
            let error = match v["op"].as_str().unwrap() {
                "decrypt" => abrir(&fija(&v["key"]), &sobre, v["context"].as_str().unwrap_or("")),
                "open_sealed" => abrir_sello(&fija(&v["public_key"]), &fija(&v["secret_key"]), &sobre),
                otra => panic!("operación sin cubrir: {otra}"),
            };
            assert_eq!(error.unwrap_err().codigo(), codigo);
        }
    }
}
