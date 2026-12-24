//! Qué tan fácil es adivinar una contraseña, como en `frontend/src/auth/password.ts`.
//!
//! La biblioteca de Rust no trae palabras en español, así que se le dan las de zxcvbn-ts
//! (`scripts/lite-claves.mjs`). Van en una sola lista y su lugar es menos exacto que en Monali: por
//! eso se piden 10 veces más intentos. Lite rechaza algunas que Monali acepta, y no al revés.

use std::sync::LazyLock;

use zeroize::Zeroizing;

use crate::base::simple;
use crate::{Error, Resultado};

const MINIMO: usize = 12;
const SUFICIENTE: u8 = 3;
/// Intentos (en potencias de 10) para llegar a cada punto. Monali: 3, 6, 8 y 10.
const PUNTOS: [f64; 4] = [3.0, 6.0, 9.0, 11.0];

static PALABRAS: LazyLock<Vec<&str>> =
    LazyLock::new(|| include_str!("../datos/palabras-es.txt").lines().collect());
/// Días, meses, números, colores…: juntas se adivinan de corrido.
static SECUENCIAS: LazyLock<Vec<String>> =
    LazyLock::new(|| include_str!("../datos/secuencias-es.txt").lines().map(simple).collect());
/// Lo primero que se le ocurre a cualquiera.
const PROPIAS: [&str; 3] = ["monali", "expediente", "consultorio"];

/// De 0 a 4. `perfil`: lo que otra persona sabe de quien la escribe (su nombre, su consultorio…).
pub fn puntos(clave: &str, perfil: &[&str]) -> u8 {
    let perfil = perfil.iter().flat_map(|dato| dato.split_whitespace());
    let conocidas: Vec<&str> = PROPIAS.into_iter().chain(perfil).collect();
    let todas = [&conocidas[..], &PALABRAS].concat();

    // Una palabra conocida no aporta más que una letra.
    let mut corta = Zeroizing::new(simple(clave));
    for palabra in conocidas.iter().map(|p| simple(p)).chain(SECUENCIAS.iter().cloned()) {
        if palabra.len() > 3 {
            corta = Zeroizing::new(corta.replace(&palabra, "a"));
        }
    }
    let intentos = |clave: &str| zxcvbn::zxcvbn(clave, &todas).guesses_log10();
    let intentos = intentos(clave).min(intentos(&corta));
    PUNTOS.iter().filter(|minimo| intentos >= **minimo).count() as u8
}

/// Lo que se le pide a una contraseña nueva.
pub fn revisar(clave: &str, perfil: &[&str]) -> Resultado<()> {
    if clave.chars().count() < MINIMO {
        Err(Error::ClaveCorta)
    } else if puntos(clave, perfil) < SUFICIENTE {
        Err(Error::ClaveDebil)
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PERFIL: [&str; 1] = ["Mariana Sintética"];

    fn codigo(clave: &str) -> &'static str {
        revisar(clave, &PERFIL).err().map_or("", |e| e.codigo())
    }

    #[test]
    fn nunca_acepta_una_que_monali_rechaza() {
        let casos: Vec<(String, u8)> =
            serde_json::from_str(include_str!("../tests/muestras/claves.json")).unwrap();
        let (mut frases, mut aceptadas) = (0, 0);
        for (clave, monali) in casos.iter().filter(|(c, _)| c.chars().count() >= MINIMO) {
            let lite = revisar(clave, &PERFIL).is_ok();
            assert!(!lite || *monali >= 3, "{clave}: Monali le da {monali}");
            if clave.split(' ').count() == 4 {
                frases += 1;
                aceptadas += i32::from(lite);
            }
        }
        assert!(frases > 40 && aceptadas * 10 >= frases * 9, "demasiado estricta: {aceptadas} de {frases}");
    }

    #[test]
    fn pide_doce_caracteres_y_una_frase_poco_comun() {
        assert_eq!(codigo("xR7#qL!2vB"), "clave_corta");
        assert_eq!(codigo("ñññññññññññ"), "clave_corta", "cuenta letras, no bytes");
        assert_eq!(codigo("contraseña sintética"), "clave_debil");
        assert_eq!(codigo("girasol tranvía cuaderno lluvia 41"), "");
        assert_eq!((puntos("", &[]), puntos("girasol tranvía cuaderno lluvia 41", &[])), (0, 4));
    }

    #[test]
    fn los_datos_del_perfil_no_cuentan() {
        let clave = "Zoraida Ficticia 77";
        assert!(revisar(clave, &[]).is_ok());
        assert_eq!(revisar(clave, &["Zoraida Ficticia"]).unwrap_err().codigo(), "clave_debil");
    }
}
