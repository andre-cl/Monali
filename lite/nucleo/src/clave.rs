//! Qué tan fácil es adivinar una contraseña: el mismo veredicto que `frontend/src/auth/password.ts`.

use crate::{Error, Resultado, adivinar};

const MINIMO: usize = 12;
const SUFICIENTE: u8 = 3;
/// Intentos que hay que pasar para llegar a cada punto.
const PUNTOS: [f64; 4] = [1e3, 1e6, 1e8, 1e10];
/// Lo primero que se le ocurre a cualquiera.
const PROPIAS: [&str; 3] = ["monali", "expediente", "consultorio"];

/// De 0 a 4. `perfil`: lo que otra persona sabe de quien la escribe (su nombre, su consultorio…).
pub fn puntos(clave: &str, perfil: &[&str]) -> u8 {
    puntos_en(clave, perfil, jiff::Zoned::now().year().into())
}

fn puntos_en(clave: &str, perfil: &[&str], anio: i32) -> u8 {
    let intentos = adivinar::intentos(clave, &[&PROPIAS, perfil].concat(), anio);
    PUNTOS.iter().filter(|minimo| intentos >= **minimo + 5.0).count() as u8
}

/// Lo que se le pide a una contraseña nueva.
pub fn revisar(clave: &str, perfil: &[&str]) -> Resultado<()> {
    // Como cuenta el navegador: casi todo es uno, y un emoji son dos.
    if clave.encode_utf16().count() < MINIMO {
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

    /// Como `CONOCIDAS` en `scripts/lite-claves.mjs`.
    const PERFIL: [&str; 3] = ["Mariana Sintética", "7654321", "Consultorio Jacaranda"];

    fn codigo(clave: &str) -> &'static str {
        revisar(clave, &PERFIL).err().map_or("", |e| e.codigo())
    }

    #[test]
    fn acepta_y_rechaza_las_mismas_que_monali() {
        #[derive(serde::Deserialize)]
        struct Muestra {
            anio: i32,
            casos: Vec<(String, u8, f64)>,
        }
        let m: Muestra = serde_json::from_str(include_str!("../tests/muestras/claves.json")).unwrap();
        assert!(m.casos.len() > 6000);
        let conocidas = [&PROPIAS[..], &PERFIL].concat();
        for (clave, monali, potencia) in &m.casos {
            // Si los intentos son los mismos, no es que hoy coincida el veredicto por casualidad.
            let intentos = adivinar::intentos(clave, &conocidas, m.anio).log10();
            assert!((intentos - potencia).abs() < 1e-5, "{clave}: {intentos}, y Monali calcula {potencia}");
            assert_eq!(puntos_en(clave, &PERFIL, m.anio), *monali, "{clave}");
        }
        let aceptadas = m.casos.iter().filter(|(_, monali, _)| *monali >= SUFICIENTE).count();
        assert!(aceptadas > 1500 && m.casos.len() - aceptadas > 1500, "hacen falta de las dos: {aceptadas}");
    }

    #[test]
    fn pide_doce_caracteres_y_una_frase_poco_comun() {
        assert_eq!(codigo("xR7#qL!2vB"), "clave_corta");
        assert_eq!(codigo("ñññññññññññ"), "clave_corta", "cuenta letras, no bytes");
        assert_eq!(codigo("enerofebreromarzo2024"), "clave_debil");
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
