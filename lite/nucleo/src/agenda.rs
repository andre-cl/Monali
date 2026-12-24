//! Fechas de la agenda. Las citas se guardan en segundos UTC y se muestran en la zona del perfil.

use jiff::civil::{Date, DateTime, Weekday};
use jiff::tz::{AmbiguousOffset, TimeZone};
use jiff::{Timestamp, ToSpan};

use crate::{Error, Resultado};

pub fn hoy(zona: &TimeZone) -> Date {
    Timestamp::now().to_zoned(zona.clone()).date()
}

/// El lunes de la semana de `fecha`.
pub fn lunes(fecha: Date) -> Date {
    fecha - i64::from(fecha.weekday().since(Weekday::Monday)).days()
}

/// Los días que se ven en el mes de `fecha`: semanas completas, de lunes a domingo.
pub fn dias_del_mes(fecha: Date) -> Vec<Date> {
    let (primero, ultimo) = (lunes(fecha.first_of_month()), lunes(fecha.last_of_month()) + 6.days());
    primero.series(1.day()).take_while(|d| *d <= ultimo).collect()
}

/// Segundos UTC de una hora local.
pub fn instante(fecha: Date, hora: i8, minuto: i8, zona: &TimeZone) -> i64 {
    aproximado(fecha.at(hora, minuto, 0, 0), zona)
}

/// Segundos UTC de una hora local. Si ese día no existe, porque el reloj se adelantó, la que le sigue.
pub(crate) fn aproximado(local: DateTime, zona: &TimeZone) -> i64 {
    local.to_zoned(zona.clone()).map_or(0, |z| z.timestamp().as_second())
}

/// Lo mismo, sin segundos sueltos, pero solo si esa hora existe ese día. Si se repite, la primera.
pub(crate) fn exacto(local: DateTime, zona: &TimeZone) -> Resultado<i64> {
    razonable(local)?;
    let local = local.date().at(local.hour(), local.minute(), 0, 0);
    let instante = zona.to_ambiguous_timestamp(local);
    if matches!(instante.offset(), AmbiguousOffset::Gap { .. }) {
        return Err(Error::Dato("hora_inexistente"));
    }
    Ok(instante.compatible().map_err(|_| Error::Dato("fecha"))?.as_second())
}

/// «24/12/26» se lee como el año 26, y cerca del año 9999 las cuentas se desbordan.
pub(crate) fn razonable(local: DateTime) -> Resultado<()> {
    if (1900..2200).contains(&local.year()) { Ok(()) } else { Err(Error::Dato("fecha")) }
}

/// La hora local de un instante.
pub fn local(segundos: i64, zona: &TimeZone) -> DateTime {
    Timestamp::from_second(segundos).unwrap_or_default().to_zoned(zona.clone()).datetime()
}

/// Día de la semana (0 = lunes), y minuto del día, en la zona dada.
pub fn lugar(segundos: i64, zona: &TimeZone) -> (i32, i32) {
    let z = local(segundos, zona);
    (z.weekday().to_monday_zero_offset().into(), i32::from(z.hour()) * 60 + i32::from(z.minute()))
}

/// Dónde va cada cita en su columna, para `(inicio, fin)`: las que se enciman van lado a lado, y cada una dice su
/// carril y entre cuántos se reparte el ancho.
pub fn carriles(citas: &[(i32, i32)]) -> Vec<(i32, i32)> {
    let mut orden: Vec<_> = (0..citas.len()).collect();
    orden.sort_by_key(|i| citas[*i].0);
    let mut lugares = vec![(0, 1); citas.len()];
    // Las del grupo que se encima, y dónde termina lo último de cada carril.
    let (mut grupo, mut fines): (Vec<usize>, Vec<i32>) = (vec![], vec![]);
    for i in orden {
        let (inicio, fin) = citas[i];
        if fines.iter().all(|f| *f <= inicio) {
            grupo.clear();
            fines.clear();
        }
        let carril = fines.iter().position(|f| *f <= inicio).unwrap_or(fines.len());
        if carril == fines.len() {
            fines.push(fin);
        } else {
            fines[carril] = fin;
        }
        grupo.push(i);
        lugares[i].0 = carril as i32;
        grupo.iter().for_each(|g| lugares[*g].1 = fines.len() as i32);
    }
    lugares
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

    #[test]
    fn el_mes_trae_semanas_completas() {
        let dias = dias_del_mes(date(2026, 2, 14)); // 1 de febrero de 2026: domingo
        assert_eq!((dias[0], dias[dias.len() - 1]), (date(2026, 1, 26), date(2026, 3, 1)));
        assert_eq!(dias.len(), 35);
        assert_eq!(dias_del_mes(date(2027, 2, 1)).len(), 28);
        assert_eq!(dias_del_mes(date(2026, 8, 31)).len(), 42);
    }

    #[test]
    fn una_hora_que_no_existe_se_rechaza_y_una_repetida_es_la_primera() {
        let tijuana = TimeZone::get("America/Tijuana").unwrap();
        let codigo = |d: Date, h| exacto(d.at(h, 30, 0, 0), &tijuana).err().map(|e| e.codigo());
        assert_eq!(codigo(date(2026, 3, 8), 2), Some("hora_inexistente"));
        assert_eq!(codigo(date(2026, 3, 8), 3), None);
        assert_eq!(codigo(date(26, 3, 8), 3), Some("fecha"));
        // El 1 de noviembre la 1:30 pasa dos veces: a las 8:30 y a las 9:30 UTC.
        let repetida = exacto(date(2026, 11, 1).at(1, 30, 0, 0), &tijuana).unwrap();
        assert_eq!(local(repetida, &TimeZone::UTC), date(2026, 11, 1).at(8, 30, 0, 0));
    }

    #[test]
    fn las_encimadas_van_lado_a_lado() {
        assert_eq!(carriles(&[]), []);
        assert_eq!(carriles(&[(0, 50), (50, 100)]), [(0, 1), (0, 1)]);
        // La tercera cabe donde terminó la primera; el grupo comparte ancho, y la última va sola.
        let citas = [(0, 50), (20, 90), (60, 80), (100, 150)];
        assert_eq!(carriles(&citas), [(0, 2), (1, 2), (0, 2), (0, 1)]);
    }
}
