//! Fechas de la agenda. Las citas se guardan en segundos UTC y se muestran en la zona del perfil.

use jiff::civil::{Date, Weekday};
use jiff::tz::TimeZone;
use jiff::{Timestamp, ToSpan};

pub fn hoy(zona: &TimeZone) -> Date {
    Timestamp::now().to_zoned(zona.clone()).date()
}

/// El lunes de la semana de `fecha`.
pub fn lunes(fecha: Date) -> Date {
    fecha - i64::from(fecha.weekday().since(Weekday::Monday)).days()
}

/// Segundos UTC de una hora local.
pub fn instante(fecha: Date, hora: i8, minuto: i8, zona: &TimeZone) -> i64 {
    let local = fecha.at(hora, minuto, 0, 0).to_zoned(zona.clone());
    local.map_or(0, |z| z.timestamp().as_second())
}

/// Día de la semana (0 = lunes), y minuto del día, en la zona dada.
pub fn lugar(segundos: i64, zona: &TimeZone) -> (i32, i32) {
    let z = Timestamp::from_second(segundos).unwrap_or_default().to_zoned(zona.clone());
    (z.weekday().to_monday_zero_offset().into(), i32::from(z.hour()) * 60 + i32::from(z.minute()))
}

#[cfg(test)]
mod tests {
    use jiff::civil::date;

    use super::*;

    #[test]
    fn la_semana_empieza_en_lunes() {
        assert_eq!(lunes(date(2026, 12, 23)), date(2026, 12, 21)); // miércoles
        assert_eq!(lunes(date(2026, 12, 21)), date(2026, 12, 21));
        assert_eq!(lunes(date(2027, 1, 3)), date(2026, 12, 28)); // domingo, cambia de año
    }

    #[test]
    fn la_hora_local_va_y_vuelve() {
        let cdmx = TimeZone::get("America/Mexico_City").unwrap();
        let t = instante(date(2026, 12, 23), 17, 30, &cdmx);
        assert_eq!(lugar(t, &cdmx), (2, 17 * 60 + 30));
        assert_eq!(lugar(t, &TimeZone::UTC), (2, 23 * 60 + 30));
    }
}
