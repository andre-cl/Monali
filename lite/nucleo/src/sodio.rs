//! La única puerta a libsodium y el único `unsafe` del proyecto (nada de criptografía propia).
//! Cada función revisa los largos antes de pasar punteros a C.
#![allow(unsafe_code)]

use std::ptr::{null, null_mut};
use std::sync::Once;

use libsodium_sys as c;
use zeroize::{Zeroize, Zeroizing};

pub const LLAVE: usize = 32;
pub const NONCE: usize = 24;
pub const ETIQUETA: usize = 16;
pub const SELLO: usize = 48;
pub const SAL: usize = 16;
pub const CABECERA_FLUJO: usize = 24;
pub const ETIQUETA_FLUJO: usize = 17;
pub const FIRMA: usize = 64;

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

/// BLAKE2b de N bytes (de 16 a 64), con llave o con `&[]` si no lleva.
pub fn blake2b<const N: usize>(mensaje: &[u8], llave: &[u8]) -> [u8; N] {
    iniciar();
    let mut out = [0u8; N];
    // SAFETY: punteros y largos salen de los mismos slices; libsodium rechaza un N o una llave fuera de rango.
    let ok = unsafe {
        c::crypto_generichash(
            out.as_mut_ptr(),
            N,
            mensaje.as_ptr(),
            mensaje.len() as u64,
            llave.as_ptr(),
            llave.len(),
        )
    };
    assert_eq!(ok, 0, "crypto_generichash con largos fijos no falla");
    out
}

pub fn sha256(datos: &[u8]) -> [u8; 32] {
    iniciar();
    let mut out = [0u8; 32];
    // SAFETY: out mide crypto_hash_sha256_BYTES; puntero y largo salen del mismo slice.
    unsafe { c::crypto_hash_sha256(out.as_mut_ptr(), datos.as_ptr(), datos.len() as u64) };
    out
}

pub fn hmac_sha256(llave: &Llave, datos: &[u8]) -> [u8; 32] {
    iniciar();
    let mut out = [0u8; 32];
    // SAFETY: out mide crypto_auth_hmacsha256_BYTES y la llave KEYBYTES; puntero y largo, del mismo slice.
    let ok = unsafe {
        c::crypto_auth_hmacsha256(out.as_mut_ptr(), datos.as_ptr(), datos.len() as u64, llave.as_ptr())
    };
    assert_eq!(ok, 0, "un HMAC en memoria no falla");
    out
}

/// La pública X25519 de una privada.
pub fn publica(privada: &Llave) -> Llave {
    iniciar();
    let mut out = [0u8; LLAVE];
    // SAFETY: las dos llaves miden 32 bytes.
    let ok = unsafe { c::crypto_scalarmult_base(out.as_mut_ptr(), privada.as_ptr()) };
    assert_eq!(ok, 0, "multiplicar por la base no falla");
    out
}

/// Par Ed25519 (pública, secreta) de una semilla.
fn par_de_firma(semilla: &Llave) -> (Llave, Zeroizing<[u8; 64]>) {
    iniciar();
    let (mut publica, mut secreta) = ([0u8; LLAVE], Zeroizing::new([0u8; 64]));
    // SAFETY: miden crypto_sign_PUBLICKEYBYTES, SECRETKEYBYTES y SEEDBYTES.
    let ok =
        unsafe { c::crypto_sign_seed_keypair(publica.as_mut_ptr(), secreta.as_mut_ptr(), semilla.as_ptr()) };
    assert_eq!(ok, 0, "derivar el par de una semilla no falla");
    (publica, secreta)
}

pub fn publica_de_firma(semilla: &Llave) -> Llave {
    par_de_firma(semilla).0
}

/// Firma Ed25519 separada del mensaje.
pub fn firmar(semilla: &Llave, mensaje: &[u8]) -> [u8; FIRMA] {
    let secreta = par_de_firma(semilla).1;
    let mut out = [0u8; FIRMA];
    // SAFETY: out mide crypto_sign_BYTES y la secreta 64; puntero y largo salen del mismo slice.
    let ok = unsafe {
        c::crypto_sign_detached(
            out.as_mut_ptr(),
            null_mut(),
            mensaje.as_ptr(),
            mensaje.len() as u64,
            secreta.as_ptr(),
        )
    };
    assert_eq!(ok, 0, "firmar en memoria no falla");
    out
}

pub fn verificar(publica: &Llave, mensaje: &[u8], firma: &[u8; FIRMA]) -> bool {
    iniciar();
    // SAFETY: la firma mide 64 bytes y la pública 32; puntero y largo salen del mismo slice.
    let ok = unsafe {
        c::crypto_sign_verify_detached(
            firma.as_ptr(),
            mensaje.as_ptr(),
            mensaje.len() as u64,
            publica.as_ptr(),
        )
    };
    ok == 0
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

/// Un flujo secretstream (XChaCha20-Poly1305): trozos en orden, y el último marcado.
pub struct Flujo(c::crypto_secretstream_xchacha20poly1305_state);

impl Drop for Flujo {
    fn drop(&mut self) {
        self.0.k.zeroize();
        self.0.nonce.zeroize();
    }
}

impl Flujo {
    fn vacio() -> Self {
        iniciar();
        Self(c::crypto_secretstream_xchacha20poly1305_state { k: [0; 32], nonce: [0; 12], _pad: [0; 8] })
    }

    /// Para cifrar: devuelve también la cabecera, que se guarda en claro.
    pub fn cifrar(llave: &Llave) -> (Self, [u8; CABECERA_FLUJO]) {
        let (mut flujo, mut cabecera) = (Self::vacio(), [0u8; CABECERA_FLUJO]);
        // SAFETY: el estado es el de libsodium; cabecera y llave miden lo que pide.
        let ok = unsafe {
            c::crypto_secretstream_xchacha20poly1305_init_push(
                &mut flujo.0,
                cabecera.as_mut_ptr(),
                llave.as_ptr(),
            )
        };
        assert_eq!(ok, 0, "empezar un flujo no falla");
        (flujo, cabecera)
    }

    pub fn abrir(llave: &Llave, cabecera: &[u8; CABECERA_FLUJO]) -> Self {
        let mut flujo = Self::vacio();
        // SAFETY: el estado es el de libsodium; cabecera y llave miden lo que pide.
        let ok = unsafe {
            c::crypto_secretstream_xchacha20poly1305_init_pull(
                &mut flujo.0,
                cabecera.as_ptr(),
                llave.as_ptr(),
            )
        };
        assert_eq!(ok, 0, "empezar un flujo no falla");
        flujo
    }

    pub fn empujar(&mut self, claro: &[u8], aad: &[u8], fin: bool) -> Vec<u8> {
        let mut out = vec![0u8; claro.len() + ETIQUETA_FLUJO];
        // SAFETY: las etiquetas son constantes de libsodium; out tiene lugar para el texto y la etiqueta.
        let ok = unsafe {
            let marca = if fin {
                c::crypto_secretstream_xchacha20poly1305_tag_final()
            } else {
                c::crypto_secretstream_xchacha20poly1305_tag_message()
            };
            c::crypto_secretstream_xchacha20poly1305_push(
                &mut self.0,
                out.as_mut_ptr(),
                null_mut(),
                claro.as_ptr(),
                claro.len() as u64,
                aad.as_ptr(),
                aad.len() as u64,
                marca,
            )
        };
        assert_eq!(ok, 0, "cifrar un trozo no falla");
        out
    }

    /// El trozo en claro y si es el último. `None` si no es el que sigue o lo cambiaron.
    pub fn jalar(&mut self, cifrado: &[u8], aad: &[u8]) -> Option<(Zeroizing<Vec<u8>>, bool)> {
        let mut out = Zeroizing::new(vec![0u8; cifrado.len().checked_sub(ETIQUETA_FLUJO)?]);
        let mut marca = 0u8;
        // SAFETY: out mide lo que el trozo menos la etiqueta; los demás largos salen de sus slices.
        let (ok, fin) = unsafe {
            let ok = c::crypto_secretstream_xchacha20poly1305_pull(
                &mut self.0,
                out.as_mut_ptr(),
                null_mut(),
                &mut marca,
                cifrado.as_ptr(),
                cifrado.len() as u64,
                aad.as_ptr(),
                aad.len() as u64,
            );
            (ok, c::crypto_secretstream_xchacha20poly1305_tag_final())
        };
        (ok == 0).then_some((out, marca == fin))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn el_flujo_va_en_orden_y_dice_cual_trozo_es_el_ultimo() {
        let llave = azar();
        let (mut cifra, cabecera) = Flujo::cifrar(&llave);
        let (uno, dos) = (cifra.empujar(b"uno", b"ad", false), cifra.empujar(b"", b"ad", true));
        assert_eq!((uno.len(), dos.len()), (3 + ETIQUETA_FLUJO, ETIQUETA_FLUJO));

        let mut abre = Flujo::abrir(&llave, &cabecera);
        assert!(abre.jalar(&dos, b"ad").is_none(), "fuera de orden");
        assert!(abre.jalar(&uno, b"otro").is_none(), "otros datos asociados");
        assert!(abre.jalar(&uno[..ETIQUETA_FLUJO - 1], b"ad").is_none(), "más corto que la etiqueta");
        let (claro, fin) = abre.jalar(&uno, b"ad").unwrap();
        assert_eq!((claro.as_slice(), fin), (&b"uno"[..], false));
        let (claro, fin) = abre.jalar(&dos, b"ad").unwrap();
        assert_eq!((claro.as_slice(), fin), (&b""[..], true));
    }

    #[test]
    fn la_firma_solo_vale_para_su_mensaje_y_su_publica() {
        let semilla = azar();
        let (firma, publica) = (firmar(&semilla, b"hola"), publica_de_firma(&semilla));
        assert!(verificar(&publica, b"hola", &firma));
        assert!(!verificar(&publica, b"adios", &firma));
        assert!(!verificar(&publica_de_firma(&azar()), b"hola", &firma));
        assert!(!verificar(&[0; LLAVE], b"hola", &firma));
    }

    #[test]
    fn sha256_da_el_resumen_conocido_de_la_cadena_vacia() {
        assert!(sha256(b"").starts_with(&[0xe3, 0xb0, 0xc4, 0x42, 0x98, 0xfc, 0x1c, 0x14]));
    }

    #[test]
    fn el_hmac_es_el_del_rfc_4231() {
        let mut llave = [0; LLAVE]; // la del caso 1 mide 20 bytes; HMAC la completa con ceros
        llave[..20].fill(0x0b);
        assert!(hmac_sha256(&llave, b"Hi There").starts_with(&[0xb0, 0x34, 0x4c, 0x61, 0xd8, 0xdb]));
    }

    #[test]
    fn lo_mas_corto_que_su_etiqueta_no_abre() {
        assert!(aead_abrir(&azar(), &azar(), &[0; ETIQUETA - 1], b"").is_none());
        assert!(abrir_sello(&azar(), &azar(), &[0; SELLO - 1]).is_none());
    }
}
