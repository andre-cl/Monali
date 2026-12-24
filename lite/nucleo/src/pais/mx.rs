//! México.

/// Las zonas horarias del país, de la más poblada a la menos.
pub const ZONAS: [&str; 12] = [
    "America/Mexico_City",
    "America/Monterrey",
    "America/Tijuana",
    "America/Merida",
    "America/Cancun",
    "America/Hermosillo",
    "America/Chihuahua",
    "America/Ciudad_Juarez",
    "America/Mazatlan",
    "America/Matamoros",
    "America/Bahia_Banderas",
    "America/Ojinaga",
];

/// Cédula profesional (SEP): 7 u 8 dígitos. Solo se revisa la forma, como en `apps/country_mx/cedula.py`.
pub fn cedula_valida(cedula: &str) -> bool {
    matches!(cedula.len(), 7 | 8) && cedula.bytes().all(|c| c.is_ascii_digit())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn la_cedula_tiene_siete_u_ocho_digitos() {
        assert!(cedula_valida("1234567") && cedula_valida("12345678"));
        for mala in ["", "123456", "123456789", "123456a", "１２３４５６７"] {
            assert!(!cedula_valida(mala), "{mala}");
        }
    }
}
