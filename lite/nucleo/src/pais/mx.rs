//! México.

use jiff::civil::{Date, Weekday};
use serde::{Deserialize, Serialize};

use crate::{Error, Resultado};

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

/// Claves de entidad de RENAPO; NE = nacido en el extranjero.
const ENTIDADES: [&str; 33] = [
    "AS", "BC", "BS", "CC", "CL", "CM", "CS", "CH", "DF", "DG", "GT", "GR", "HG", "JC", "MC", "MN", "MS",
    "NT", "NL", "OC", "PL", "QT", "QR", "SP", "SL", "SR", "TC", "TS", "TL", "VZ", "YN", "ZS", "NE",
];

/// Lo que México agrega a la ficha de un paciente: el objeto `pais` de Monali.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Ficha {
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub curp: String,
}

impl Ficha {
    /// Sin espacios, en mayúsculas y con todo válido, o qué está mal.
    pub fn limpia(&self) -> Resultado<Self> {
        let curp = self.curp.trim().to_uppercase();
        if !curp.is_empty() {
            revisar_curp(&curp)?;
        }
        Ok(Self { curp })
    }

    /// Lo que es de una sola persona. Vacío si no se sabe.
    pub fn clave(&self) -> &str {
        &self.curp
    }
}

/// CURP (RENAPO), como `apps/country_mx/curp.py`: cuatro letras del nombre, fecha AAMMDD, sexo, entidad, tres
/// consonantes, homoclave (dígito si nació antes de 2000, letra desde 2000) y dígito verificador.
fn revisar_curp(curp: &str) -> Resultado<()> {
    let c = curp.as_bytes();
    let consonante = |c: u8| c.is_ascii_uppercase() && !b"AEIOU".contains(&c);
    let forma = c.len() == 18
        && c.iter().enumerate().all(|(i, &c)| match i {
            1 => b"AEIOUX".contains(&c),
            0 | 2 | 3 | 11 | 12 => c.is_ascii_uppercase(),
            4..=9 | 17 => c.is_ascii_digit(),
            10 => b"HMX".contains(&c),
            13..=15 => consonante(c),
            _ => c.is_ascii_uppercase() || c.is_ascii_digit(),
        });
    if !forma || !ENTIDADES.contains(&&curp[11..13]) {
        return Err(Error::Dato("curp"));
    }
    let numero = |i: usize| i16::from(c[i] - b'0') * 10 + i16::from(c[i + 1] - b'0');
    let siglo = if c[16].is_ascii_digit() { 1900 } else { 2000 };
    Date::new(siglo + numero(4), numero(6) as i8, numero(8) as i8).map_err(|_| Error::Dato("curp_fecha"))?;
    if digito(&c[..17]) != c[17] {
        return Err(Error::Dato("curp_digito"));
    }
    Ok(())
}

/// El dígito verificador de los primeros 17 caracteres, que ya tienen su forma.
fn digito(primeros: &[u8]) -> u8 {
    let suma: u32 = (primeros.iter().zip((2..=18).rev()))
        .map(|(&c, peso)| {
            let valor = match c {
                b'0'..=b'9' => c - b'0',
                b'A'..=b'N' => c - b'A' + 10,
                _ => c - b'A' + 11, // después de la N va la Ñ
            };
            u32::from(valor) * peso
        })
        .sum();
    b'0' + ((10 - suma % 10) % 10) as u8
}

/// Días de descanso obligatorio (Ley Federal del Trabajo, artículo 74), como `apps/country_mx/holidays.py`. Los de
/// elecciones no se pueden saber por adelantado.
pub fn festivos(anio: i16) -> Vec<Date> {
    let dia = |mes, dia| Date::new(anio, mes, dia).ok();
    let lunes = |mes, cual| dia(mes, 1)?.nth_weekday_of_month(cual, Weekday::Monday).ok();
    let mut dias =
        vec![dia(1, 1), lunes(2, 1), lunes(3, 3), dia(5, 1), dia(9, 16), lunes(11, 3), dia(12, 25)];
    if anio % 6 == 2 {
        dias.push(dia(10, 1)); // cambia la presidencia
    }
    dias.into_iter().flatten().collect()
}

/// Una CURP inventada y válida, distinta para cada `i` hasta 9,261.
pub fn curp_inventada(nacimiento: Date, i: usize) -> String {
    let letra = |i: usize| char::from(b"BCDFGHJKLMNPQRSTVWXYZ"[i % 21]);
    let homoclave = if nacimiento.year() < 2000 { '0' } else { 'A' };
    let (fecha, tres) = (nacimiento.strftime("%y%m%d"), [letra(i), letra(i / 21), letra(i / 441)]);
    let primeros = format!("XEXX{fecha}XNE{}{homoclave}", tres.iter().collect::<String>());
    format!("{primeros}{}", char::from(digito(primeros.as_bytes())))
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

    fn curp(curp: &str) -> &'static str {
        Ficha { curp: curp.into() }.limpia().err().map_or("", |e| e.codigo())
    }

    /// Los mismos casos que `backend/tests/country_mx/test_curp.py`.
    #[test]
    fn la_curp_se_revisa_como_en_monali() {
        for buena in ["GODE561231HDFRRN00", "GODE000229HDFRRNA8", "  gode561231hdfrrn00 ", ""] {
            assert_eq!(curp(buena), "", "{buena}");
        }
        let limpia = Ficha { curp: " gode561231hdfrrn00 ".into() }.limpia().unwrap();
        assert_eq!(limpia.clave(), "GODE561231HDFRRN00");
        for (mala, codigo) in [
            ("GODE561231HDFRRN0", "curp"),
            ("GODE561231HDFRRN091", "curp"),
            ("G0DE561231HDFRRN09", "curp"),
            ("GODE561231HQORRN02", "curp"),
            ("GODE561231HDFLNO09", "curp"),
            ("GODE561231ZDFRRN00", "curp"),
            ("GODE561231HXXRRN09", "curp"),
            ("GÓDE561231HDFRRN0", "curp"),
            ("GODE561231HDFRRNÑ0", "curp"),
            ("GODE561331HDFRRN09", "curp_fecha"),
            ("GODE560230HDFRRN01", "curp_fecha"),
            ("GODE000229HDFRRN08", "curp_fecha"), // en 1900 no hubo 29 de febrero
        ] {
            assert_eq!(curp(mala), codigo, "{mala}");
        }
        for otro in '1'..='9' {
            assert_eq!(curp(&format!("GODE561231HDFRRN0{otro}")), "curp_digito");
        }
    }

    #[test]
    fn las_inventadas_son_validas_y_no_se_repiten() {
        let vistas: std::collections::BTreeSet<_> = (0..5000)
            .map(|i| curp_inventada(Date::constant(if i % 2 == 0 { 1990 } else { 2004 }, 5, 1), i))
            .collect();
        assert_eq!(vistas.len(), 5000);
        assert!(vistas.iter().all(|c| curp(c).is_empty()));
    }

    /// Los mismos casos que `backend/tests/country_mx/test_holidays.py`.
    #[test]
    fn los_festivos_son_los_de_monali() {
        let d = |anio, mes, dia| Date::constant(anio, mes, dia);
        let de_2026 =
            [(1, 1), (2, 2), (3, 16), (5, 1), (9, 16), (11, 16), (12, 25)].map(|(m, dia)| d(2026, m, dia));
        assert_eq!(festivos(2026), de_2026);
        assert!(festivos(2030).contains(&d(2030, 10, 1)));
        assert!(!festivos(2027).contains(&d(2027, 10, 1)));
    }
}
