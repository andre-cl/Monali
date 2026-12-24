//! Dinero en centavos enteros: nunca pasa por un flotante.

/// Lo más que cabe en Monali: ocho cifras y dos decimales.
pub const MAXIMO: i64 = 9_999_999_999;

/// Centavos de lo que alguien escribe: «1,200.50», «$800», «800.5». `None` si no es un monto.
pub fn centavos(texto: &str) -> Option<i64> {
    let limpio = texto.trim().trim_start_matches('$').trim();
    let (pesos, decimales) = limpio.split_once('.').unwrap_or((limpio, ""));
    let digitos = |t: &str| t.bytes().all(|c| c.is_ascii_digit());
    // «12,50» no son 1,250 pesos: la coma solo separa miles.
    let mut grupos = pesos.split(',');
    let primero = grupos.next()?;
    let con_comas = pesos.contains(',');
    if primero.is_empty()
        || !digitos(primero)
        || con_comas && primero.len() > 3
        || !grupos.all(|g| g.len() == 3 && digitos(g))
        || decimales.len() > 2
        || !digitos(decimales)
        || limpio.ends_with('.')
    {
        return None;
    }
    format!("{}{decimales:0<2}", pesos.replace(',', "")).parse().ok().filter(|c| *c <= MAXIMO)
}

/// «1,200.50», sin signo de pesos.
pub fn monto(centavos: i64) -> String {
    let pesos = (centavos / 100).unsigned_abs().to_string();
    let mut out = String::from(if centavos < 0 { "-" } else { "" });
    for (i, c) in pesos.chars().enumerate() {
        if i > 0 && (pesos.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    format!("{out}.{:02}", (centavos % 100).abs())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lo_escrito_son_centavos_exactos_o_nada() {
        for (texto, esperado) in [
            ("800", 80_000),
            (" $1,200.50 ", 120_050),
            ("0", 0),
            ("0.1", 10),
            ("0.29", 29), // en flotante, por cien da 28.999…
            ("99,999,999.99", MAXIMO),
            ("12345", 1_234_500),
        ] {
            assert_eq!(centavos(texto), Some(esperado), "{texto}");
        }
        for malo in [
            "",
            "-1",
            "12,50",
            "1,2",
            "1234,567",
            "1.234",
            "8.",
            ".5",
            "ocho",
            "1e3",
            "100000000",
            "1 2",
            ",",
        ] {
            assert_eq!(centavos(malo), None, "{malo}");
        }
    }

    #[test]
    fn el_monto_se_escribe_con_dos_decimales() {
        for (centavos, esperado) in [
            (0, "0.00"),
            (5, "0.05"),
            (80_000, "800.00"),
            (120_050, "1,200.50"),
            (MAXIMO, "99,999,999.99"),
            (-5, "-0.05"),
        ] {
            assert_eq!(monto(centavos), esperado);
        }
    }
}
