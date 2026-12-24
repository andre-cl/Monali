//! Cuándo se atiende: el horario de cada semana, los días libres, el horario extra y los festivos, con las reglas
//! de `backend/apps/scheduling/services.py`.

use jiff::civil::{Date, DateTime, Time};
use jiff::tz::TimeZone;
use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};

use crate::agenda::{aproximado, local, razonable};
use crate::base::{Boveda, ahora};
use crate::bitacora::Accion;
use crate::pais::mx;
use crate::{Error, Resultado, llaves};

const HORARIO: &str = "horario";
/// En minutos, como en Monali.
const DESCANSO_MAXIMO: i64 = 120;

/// Un tramo de cada semana.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub struct Regla {
    /// 0 = lunes.
    pub dia: i8,
    pub desde: Time,
    pub hasta: Time,
}

/// Sin reglas no se puede agendar, salvo en horario extra.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Horario {
    pub reglas: Vec<Regla>,
    /// Minutos entre una cita y otra.
    pub descanso: i64,
    /// Trabaja los festivos oficiales. De fábrica no: se bloquean.
    pub festivos: bool,
}

/// Un tramo fuera de lo normal, en segundos UTC.
#[derive(Clone, Debug, PartialEq)]
pub struct Excepcion {
    pub uid: String,
    pub inicio: i64,
    pub fin: i64,
    /// Horario extra; si no, tiempo libre.
    pub extra: bool,
}

impl Horario {
    /// ¿Se atiende de `inicio` a `fin`? Un día libre gana a todo, y un horario extra abre también un festivo.
    pub(crate) fn abierto(&self, excepciones: &[Excepcion], inicio: i64, fin: i64, zona: &TimeZone) -> bool {
        if excepciones.iter().any(|e| !e.extra && e.inicio < fin && e.fin > inicio) {
            return false;
        }
        if excepciones.iter().any(|e| e.extra && e.inicio <= inicio && e.fin >= fin) {
            return true;
        }
        let (desde, hasta) = (local(inicio, zona), local(fin, zona));
        // shortcut: sin citas que crucen la medianoche, como en Monali; con horario extra sí se puede.
        desde.date() == hasta.date()
            && !self.cierra(desde.date())
            && self.reglas.iter().any(|r| {
                r.dia == desde.weekday().to_monday_zero_offset()
                    && r.desde <= desde.time()
                    && r.hasta >= hasta.time()
            })
    }

    /// Es festivo oficial y no se trabaja.
    pub fn cierra(&self, dia: Date) -> bool {
        !self.festivos && mx::festivos(dia.year()).contains(&dia)
    }
}

impl Boveda {
    pub fn horario(&self) -> Resultado<Horario> {
        Ok(self.leer(HORARIO)?.unwrap_or_default())
    }

    /// Reemplaza el horario completo. Las citas que ya estaban no cambian.
    pub fn guardar_horario(&self, horario: &Horario) -> Resultado<()> {
        if horario.reglas.iter().any(|r| !(0..=6).contains(&r.dia) || r.desde >= r.hasta) {
            return Err(Error::Dato("horario"));
        }
        if !(0..=DESCANSO_MAXIMO).contains(&horario.descanso) {
            return Err(Error::Dato("descanso_minutos"));
        }
        let mut horario = horario.clone();
        horario.reglas.sort_unstable();
        self.juntos(|| {
            self.guardar(HORARIO, &horario)?;
            let datos = [("reglas", horario.reglas.len() as i64), ("festivos", horario.festivos.into())];
            self.registrar(Accion::Disponibilidad, "", &datos)
        })
    }

    /// Las que tocan `[desde, hasta)`, en orden.
    pub(crate) fn excepciones_entre(&self, desde: i64, hasta: i64) -> Resultado<Vec<Excepcion>> {
        let mut consulta = self.con.prepare_cached(
            "SELECT uid, inicio, fin, clase = 'extra' FROM excepcion WHERE inicio < ?2 AND fin > ?1
             ORDER BY inicio, uid",
        )?;
        let filas = consulta.query_map([desde, hasta], |f| {
            Ok(Excepcion { uid: f.get(0)?, inicio: f.get(1)?, fin: f.get(2)?, extra: f.get(3)? })
        })?;
        Ok(filas.collect::<Result<_, _>>()?)
    }

    /// Las que no han terminado: las demás ya no cambian nada.
    pub fn excepciones(&self) -> Resultado<Vec<Excepcion>> {
        self.excepciones_entre(ahora() / 1000, i64::MAX)
    }

    /// Un día libre o un horario extra, en hora local. No cancela las citas que ya haya ahí.
    pub fn agregar_excepcion(&self, desde: DateTime, hasta: DateTime, extra: bool) -> Resultado<String> {
        razonable(desde)?;
        razonable(hasta)?;
        let zona = self.perfil()?.zona();
        let (inicio, fin) = (aproximado(desde, &zona), aproximado(hasta, &zona));
        if fin <= inicio {
            return Err(Error::Dato("excepcion"));
        }
        self.juntos(|| {
            let uid = llaves::uid();
            let clase = if extra { "extra" } else { "bloqueo" };
            self.con
                .execute("INSERT INTO excepcion VALUES (?, ?, ?, ?)", params![uid, inicio, fin, clase])?;
            self.registrar(Accion::Excepcion, &uid, &[("extra", extra.into())])?;
            Ok(uid)
        })
    }

    pub fn quitar_excepcion(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            let quitada =
                self.con.query_row("DELETE FROM excepcion WHERE uid = ? RETURNING uid", [uid], |_| Ok(()));
            quitada.optional()?.ok_or(Error::NoEsta)?;
            self.registrar(Accion::ExcepcionBaja, uid, &[])
        })
    }
}

#[cfg(test)]
mod tests {
    use jiff::civil::{date, time};

    use super::*;
    use crate::pruebas::{CLAVE, abre, codigo, crear};

    fn regla(dia: i8, desde: i8, hasta: i8) -> Regla {
        Regla { dia, desde: time(desde, 0, 0, 0), hasta: time(hasta, 0, 0, 0) }
    }

    /// Como `test_availability` de Monali.
    #[test]
    fn el_horario_se_reemplaza_completo_o_dice_que_esta_mal() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        assert_eq!(b.horario().unwrap(), Horario::default());
        let bueno = Horario { reglas: vec![regla(1, 9, 14), regla(0, 9, 14)], descanso: 10, festivos: true };
        b.guardar_horario(&bueno).unwrap();
        for (malo, esperado) in [
            (Horario { reglas: vec![regla(7, 9, 10)], ..bueno.clone() }, "horario"),
            (Horario { reglas: vec![regla(1, 10, 9)], ..bueno.clone() }, "horario"),
            (Horario { reglas: vec![regla(1, 10, 10)], ..bueno.clone() }, "horario"),
            (Horario { descanso: 121, ..bueno.clone() }, "descanso_minutos"),
            (Horario { descanso: -1, ..bueno.clone() }, "descanso_minutos"),
        ] {
            assert_eq!(codigo(b.guardar_horario(&malo)), esperado);
        }
        drop(b);
        let b = abre(dir.path(), CLAVE).unwrap();
        let guardado = b.horario().unwrap();
        assert_eq!(guardado.reglas, [regla(0, 9, 14), regla(1, 9, 14)]);
        assert_eq!((guardado.descanso, guardado.festivos), (10, true));
    }

    /// Como `test_past_exceptions_are_hidden` de Monali.
    #[test]
    fn las_excepciones_que_ya_terminaron_no_se_listan() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let futura = date(2150, 1, 10).at(9, 0, 0, 0);
        b.agregar_excepcion(date(2020, 1, 1).at(9, 0, 0, 0), date(2020, 1, 1).at(12, 0, 0, 0), true).unwrap();
        let uid = b.agregar_excepcion(futura, date(2150, 1, 11).at(0, 0, 0, 0), false).unwrap();
        let zona = b.perfil().unwrap().zona();
        let vistas = b.excepciones().unwrap();
        assert_eq!(vistas.len(), 1);
        assert_eq!((local(vistas[0].inicio, &zona), vistas[0].extra), (futura, false));
        assert_eq!(codigo(b.agregar_excepcion(futura, futura, true)), "excepcion");
        assert_eq!(codigo(b.agregar_excepcion(futura, date(26, 1, 1).at(0, 0, 0, 0), true)), "fecha");
        b.quitar_excepcion(&uid).unwrap();
        assert_eq!(codigo(b.quitar_excepcion(&uid)), "no_esta");
        assert!(b.excepciones().unwrap().is_empty());
    }
}
