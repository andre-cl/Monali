//! La única puerta a libsodium y el único `unsafe` del proyecto (nada de criptografía propia).
//! Cada función revisa los largos antes de pasar punteros a C.
#![allow(unsafe_code)]

use std::ptr::{null, null_mut};
use std::sync::Once;

use libsodium_sys as c;

pub const LLAVE: usize = 32;
pub const NONCE: usize = 24;
pub const ETIQUETA: usize = 16;
pub const SELLO: usize = 48;
pub const SAL: usize = 16;

pub type Llave = [u8; LLAVE];

fn iniciar() {
    static UNA_VEZ: Once = Once::new();
    // SAFETY: sodium_init no recibe punteros; Once evita llamarla a la vez desde dos hilos.
    UNA_VEZ.call_once(|| assert!(unsafe { c::sodium_init() } >= 0, "libsodium no arrancó"));
}

pub fn azar<const N: usize>() -> [u8; N] {
    iniciar();
    let mut out = [0u8; N];
    // SAFETY: out mide N bytes.
    unsafe { c::randombytes_buf(out.as_mut_ptr().cast(), N) };
    out
}

/// Argon2id13. `None` si no alcanza la memoria o los límites no son válidos.
pub fn argon2id(clave: &[u8], sal: &[u8; SAL], ops: u64, mem: usize) -> Option<Llave> {
    iniciar();
    let mut out = [0u8; LLAVE];
    // SAFETY: punteros y largos salen de los mismos slices; la sal mide crypto_pwhash_SALTBYTES.
    let ok = unsafe {
        c::crypto_pwhash(
            out.as_mut_ptr(),
            LLAVE as u64,
            clave.as_ptr().cast(),
            clave.len() as u64,
            sal.as_ptr(),
            ops,
            mem,
            c::crypto_pwhash_alg_argon2id13(),
        )
    };
    (ok == 0).then_some(out)
}

/// BLAKE2b-256 con llave.
pub fn blake2b(mensaje: &[u8], llave: &Llave) -> Llave {
    iniciar();
    let mut out = [0u8; LLAVE];
    // SAFETY: punteros y largos salen de los mismos slices; 32 está entre los mínimos y máximos.
    let ok = unsafe {
        c::crypto_generichash(
            out.as_mut_ptr(),
            LLAVE,
            mensaje.as_ptr(),
            mensaje.len() as u64,
            llave.as_ptr(),
            LLAVE,
        )
    };
    assert_eq!(ok, 0, "crypto_generichash con largos fijos no falla");
    out
}

/// XChaCha20-Poly1305-IETF.
pub fn aead_cifrar(llave: &Llave, nonce: &[u8; NONCE], claro: &[u8], aad: &[u8]) -> Vec<u8> {
    iniciar();
    let mut out = vec![0u8; claro.len() + ETIQUETA];
    // SAFETY: out tiene lugar para el texto y la etiqueta; llave y nonce miden lo que pide libsodium.
    let ok = unsafe {
        c::crypto_aead_xchacha20poly1305_ietf_encrypt(
            out.as_mut_ptr(),
            null_mut(),
            claro.as_ptr(),
            claro.len() as u64,
            aad.as_ptr(),
            aad.len() as u64,
            null(),
            nonce.as_ptr(),
            llave.as_ptr(),
        )
    };
    assert_eq!(ok, 0, "cifrar en memoria no falla");
    out
}

pub fn aead_abrir(llave: &Llave, nonce: &[u8; NONCE], cifrado: &[u8], aad: &[u8]) -> Option<Vec<u8>> {
    iniciar();
    let mut out = vec![0u8; cifrado.len().checked_sub(ETIQUETA)?];
    // SAFETY: out mide lo que el texto cifrado menos la etiqueta.
    let ok = unsafe {
        c::crypto_aead_xchacha20poly1305_ietf_decrypt(
            out.as_mut_ptr(),
            null_mut(),
            null_mut(),
            cifrado.as_ptr(),
            cifrado.len() as u64,
            aad.as_ptr(),
            aad.len() as u64,
            nonce.as_ptr(),
            llave.as_ptr(),
        )
    };
    (ok == 0).then_some(out)
}

pub fn sellar(publica: &Llave, claro: &[u8]) -> Vec<u8> {
    iniciar();
    let mut out = vec![0u8; claro.len() + SELLO];
    // SAFETY: out tiene lugar para el sello; la pública mide 32 bytes.
    let ok =
        unsafe { c::crypto_box_seal(out.as_mut_ptr(), claro.as_ptr(), claro.len() as u64, publica.as_ptr()) };
    assert_eq!(ok, 0, "sellar en memoria no falla");
    out
}

pub fn abrir_sello(publica: &Llave, privada: &Llave, cifrado: &[u8]) -> Option<Vec<u8>> {
    iniciar();
    let mut out = vec![0u8; cifrado.len().checked_sub(SELLO)?];
    // SAFETY: out mide lo que el texto cifrado menos el sello; las llaves miden 32 bytes.
    let ok = unsafe {
        c::crypto_box_seal_open(
            out.as_mut_ptr(),
            cifrado.as_ptr(),
            cifrado.len() as u64,
            publica.as_ptr(),
            privada.as_ptr(),
        )
    };
    (ok == 0).then_some(out)
}
