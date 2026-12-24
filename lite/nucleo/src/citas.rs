//! Las citas: agendar, reagendar, cambiar de estado y las series, con las mismas reglas y códigos que
//! `backend/apps/scheduling/services.py`. Una sola persona atiende: donde Monali distingue terapeutas, aquí hay uno.

use jiff::ToSpan;
use jiff::civil::{Date, DateTime};
use rusqlite::{OptionalExtension, Row, Transaction, params};

use crate::agenda::{exacto, razonable};
use crate::base::Boveda;
use crate::bitacora::Accion;
use crate::servicios::{Modalidad, Tipo, contexto};
use crate::sodio::Llave;
use crate::{Error, Resultado, base, llaves, sobre};

/// Cuántas citas caben en una serie.
pub const VECES: std::ops::RangeInclusive<usize> = 2..=52;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Estado {
    #[default]
    Solicitada,
    Confirmada,
    /// La única que libera su hora.
    Cancelada,
    NoAsistio,
    /// Ya no se mueve ni se cancela, y su precio ya no cambia.
    Completada,
}

impl Estado {
    pub const TODOS: [Self; 5] =
        [Self::Solicitada, Self::Confirmada, Self::Cancelada, Self::NoAsistio, Self::Completada];

    /// Como se guarda, igual que en Monali.
    pub fn codigo(self) -> &'static str {
        ["solicitada", "confirmada", "cancelada", "no_asistio", "completada"][self as usize]
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Cita {
    pub uid: String,
    pub paciente: String,
    pub tipo: String,
    /// `None`: en línea.
    pub sala: Option<String>,
    /// La misma en todas las que se agendaron juntas.
    pub serie: Option<String>,
    /// Segundos UTC.
    pub inicio: i64,
    pub fin: i64,
    pub estado: Estado,
    /// En centavos. `None` hasta completarla: mientras, vale lo que diga su tipo.
    pub precio: Option<i64>,
}

/// Lo que se pide al agendar. `inicio` es hora local; termina según lo que dura el tipo.
#[derive(Clone, Copy, Debug)]
pub struct Pedido<'a> {
    pub paciente: &'a str,
    pub tipo: &'a str,
    pub sala: Option<&'a str>,
    pub inicio: DateTime,
    pub estado: Estado,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Cada {
    Semana,
    Quincena,
    /// El mismo día de cada mes. Los meses que no lo tienen se saltan, como en Monali.
    Mes,
}

impl Cada {
    fn fechas(self, primera: Date, veces: usize) -> Vec<Date> {
        let paso = |n: i64| match self {
            Self::Semana => primera.checked_add((7 * n).days()).ok(),
            Self::Quincena => primera.checked_add((14 * n).days()).ok(),
            Self::Mes => {
                let mes = primera.first_of_month().checked_add(n.months()).ok()?;
                Date::new(mes.year(), mes.month(), primera.day()).ok()
            }
        };
        // Todo día se repite al menos cada ocho años: con este tope siempre alcanza.
        (0..12 * 8 * 52).filter_map(paso).take(veces).collect()
    }
}

const COLUMNAS: &str = "c.uid, c.paciente, c.tipo, c.sala, c.serie, c.inicio, c.fin, c.estado, c.precio
    FROM cita c JOIN paciente_visible p ON p.uid = c.paciente";

fn leer(f: &Row<'_>) -> rusqlite::Result<Cita> {
    let estado: String = f.get(7)?;
    Ok(Cita {
        uid: f.get(0)?,
        paciente: f.get(1)?,
        tipo: f.get(2)?,
        sala: f.get(3)?,
        serie: f.get(4)?,
        inicio: f.get(5)?,
        fin: f.get(6)?,
        estado: Estado::TODOS.into_iter().find(|e| e.codigo() == estado).unwrap_or_default(),
        precio: f.get(8)?,
    })
}

impl Boveda {
    /// Citas que empiezan en `[desde, hasta)`, sin las de pacientes bloqueados. Queda en la bitácora.
    pub fn citas(&self, desde: i64, hasta: i64) -> Resultado<Vec<Cita>> {
        self.juntos(|| {
            let mut consulta = self.con.prepare(&format!(
                "SELECT {COLUMNAS} WHERE c.inicio >= ? AND c.inicio < ? ORDER BY c.inicio, c.uid"
            ))?;
            let citas = consulta.query_map([desde, hasta], leer)?.collect::<Result<Vec<_>, _>>()?;
            self.registrar(Accion::AgendaVer, "", &[("resultados", citas.len() as i64)])?;
            Ok(citas)
        })
    }

    /// Una cita, si se puede ver.
    pub fn cita(&self, uid: &str) -> Resultado<Cita> {
        let consulta = format!("SELECT {COLUMNAS} WHERE c.uid = ?");
        self.con.query_row(&consulta, [uid], leer).optional()?.ok_or(Error::NoEsta)
    }

    /// La agenda y devuelve su uid, o dice por qué no se puede: `hora_inexistente`, `sala`, `fuera_de_horario`,
    /// `consultorio` (la sala está ocupada), `terapeuta` (ya hay otra cita) o `descanso`.
    pub fn agendar(&self, pedido: &Pedido<'_>) -> Resultado<String> {
        self.juntos(|| {
            let uid = self.poner(pedido, None)?;
            self.registrar(Accion::CitaAlta, &uid, &[("estado", pedido.estado as i64)])?;
            Ok(uid)
        })
    }

    /// Una cita en cada fecha, a la misma hora local, o ninguna: `Error::Serie` trae todas las que no se pueden.
    /// Devuelve el uid de la serie.
    pub fn agendar_serie(&self, pedido: &Pedido<'_>, cada: Cada, veces: usize) -> Resultado<String> {
        if !VECES.contains(&veces) {
            return Err(Error::Dato("regla"));
        }
        razonable(pedido.inicio)?;
        self.juntos(|| {
            let (serie, mut chocan) = (llaves::uid(), vec![]);
            for fecha in cada.fechas(pedido.inicio.date(), veces) {
                let inicio = fecha.to_datetime(pedido.inicio.time());
                match self.poner(&Pedido { inicio, ..*pedido }, Some(&serie)) {
                    Ok(_) => {}
                    Err(Error::Dato(codigo)) => chocan.push((fecha, codigo)),
                    Err(otro) => return Err(otro),
                }
            }
            if !chocan.is_empty() {
                return Err(Error::Serie(chocan));
            }
            self.registrar(Accion::Serie, &serie, &[("citas", veces as i64)])?;
            Ok(serie)
        })
    }

    fn poner(&self, pedido: &Pedido<'_>, serie: Option<&str>) -> Resultado<String> {
        let paciente = "SELECT 1 FROM paciente_visible WHERE uid = ?";
        if !self.con.prepare_cached(paciente)?.exists([pedido.paciente])? {
            return Err(Error::NoEsta);
        }
        let tipo = self.tipo(pedido.tipo)?;
        if !tipo.activo {
            return Err(Error::NoEsta);
        }
        let inicio = exacto(pedido.inicio, &self.perfil()?.zona())?;
        let cita = Cita {
            uid: llaves::uid(),
            paciente: pedido.paciente.into(),
            tipo: tipo.uid.clone(),
            sala: pedido.sala.map(Into::into),
            serie: serie.map(Into::into),
            inicio,
            fin: inicio + tipo.duracion * 60,
            estado: pedido.estado,
            precio: (pedido.estado == Estado::Completada).then_some(tipo.precio),
        };
        self.revisar(&cita, &tipo)?;
        self.con.prepare_cached("INSERT INTO cita VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")?.execute(params![
            cita.uid,
            cita.paciente,
            cita.tipo,
            cita.sala,
            cita.serie,
            cita.inicio,
            cita.fin,
            cita.estado.codigo(),
            cita.precio
        ])?;
        Ok(cita.uid)
    }

    /// La mueve a otra hora local o a otra sala. Dura lo que hoy diga su tipo.
    pub fn reagendar(&self, uid: &str, inicio: DateTime, sala: Option<&str>) -> Resultado<()> {
        self.cambiar_cita(uid, |cita, tipo| {
            cita.inicio = exacto(inicio, &self.perfil()?.zona())?;
            cita.fin = cita.inicio + tipo.duracion * 60;
            cita.sala = sala.map(Into::into);
            Ok(())
        })
    }

    /// Cambia su estado. Si queda activa se revisa todo otra vez: su hora pudo ocuparse mientras tanto.
    pub fn marcar(&self, uid: &str, estado: Estado) -> Resultado<()> {
        self.cambiar_cita(uid, |cita, _| {
            cita.estado = estado;
            Ok(())
        })
    }

    fn cambiar_cita(
        &self,
        uid: &str,
        cambio: impl FnOnce(&mut Cita, &Tipo) -> Resultado<()>,
    ) -> Resultado<()> {
        self.juntos(|| {
            let mut cita = self.cita(uid)?;
            if cita.estado == Estado::Completada {
                return Err(Error::Dato("completada"));
            }
            let tipo = self.tipo(&cita.tipo)?;
            cambio(&mut cita, &tipo)?;
            if cita.estado != Estado::Cancelada {
                self.revisar(&cita, &tipo)?;
            }
            cita.precio = (cita.estado == Estado::Completada).then_some(tipo.precio);
            self.uno(
                "UPDATE cita SET sala = ?2, inicio = ?3, fin = ?4, estado = ?5, precio = ?6 WHERE uid = ?1",
                params![uid, cita.sala, cita.inicio, cita.fin, cita.estado.codigo(), cita.precio],
            )?;
            self.registrar(Accion::CitaEditar, uid, &[("estado", cita.estado as i64)])
        })
    }

    /// Cancela las citas de la serie que empiezan desde `desde` (segundos UTC), y dice cuántas. Las completadas
    /// se quedan.
    pub fn cancelar_serie(&self, serie: &str, desde: i64) -> Resultado<usize> {
        self.juntos(|| {
            let visible =
                "SELECT 1 FROM cita c JOIN paciente_visible p ON p.uid = c.paciente WHERE serie = ?";
            if !self.con.prepare(visible)?.exists([serie])? {
                return Err(Error::NoEsta);
            }
            let canceladas = self.con.execute(
                "UPDATE cita SET estado = 'cancelada'
                 WHERE serie = ? AND inicio >= ? AND estado NOT IN ('cancelada', 'completada')",
                params![serie, desde],
            )?;
            self.registrar(Accion::SerieCancelar, serie, &[("canceladas", canceladas as i64)])?;
            Ok(canceladas)
        })
    }

    pub(crate) fn tipo(&self, uid: &str) -> Resultado<Tipo> {
        let mut consulta = self.con.prepare_cached("SELECT sobre FROM tipo WHERE uid = ?")?;
        let sobre: Option<Vec<u8>> = consulta.query_row([uid], |f| f.get(0)).optional()?;
        let tipo: Tipo = self.abrir_json(&sobre.ok_or(Error::NoEsta)?, &contexto("tipo", uid))?;
        Ok(Tipo { uid: uid.into(), ..tipo })
    }

    /// Las reglas, en el orden en que mejor se explican. La base impide aparte que dos se encimen.
    fn revisar(&self, cita: &Cita, tipo: &Tipo) -> Resultado<()> {
        if let Some(sala) = &cita.sala
            && !self.con.prepare_cached("SELECT 1 FROM sala WHERE uid = ?")?.exists([sala])?
        {
            return Err(Error::NoEsta);
        }
        let choca = |codigo| Err(Error::Dato(codigo));
        match (tipo.modalidad, &cita.sala) {
            (Modalidad::EnLinea, Some(_)) | (Modalidad::Presencial, None) => return choca("sala"),
            _ => {}
        }
        let (horario, zona) = (self.horario()?, self.perfil()?.zona());
        let excepciones = self.excepciones_entre(cita.inicio, cita.fin)?;
        if !horario.abierto(&excepciones, cita.inicio, cita.fin, &zona) {
            return choca("fuera_de_horario");
        }
        // Las de alguien bloqueado no se ven, pero su hora sigue ocupada.
        let otra = |holgura: i64, sala: Option<&str>| -> Resultado<bool> {
            let mut consulta = self.con.prepare_cached(
                "SELECT 1 FROM cita WHERE uid <> ?1 AND estado <> 'cancelada' AND inicio < ?2 AND fin > ?3
                 AND (?4 IS NULL OR sala = ?4)",
            )?;
            Ok(consulta.exists(params![cita.uid, cita.fin + holgura, cita.inicio - holgura, sala])?)
        };
        if cita.sala.is_some() && otra(0, cita.sala.as_deref())? {
            return choca("consultorio");
        }
        if otra(0, None)? {
            return choca("terapeuta");
        }
        if otra(horario.descanso * 60, None)? {
            return choca("descanso");
        }
        Ok(())
    }
}

/// El tipo que `v3.sql` crea para las citas del prototipo, si las hay. Duraban 50 minutos y no tenían precio.
pub(crate) fn con_tipo(tx: &Transaction<'_>, llave: &Llave) -> Resultado<()> {
    let nuevo: Option<String> = tx.query_row("SELECT uid FROM tipo", [], |f| f.get(0)).optional()?;
    let Some(uid) = nuevo else { return Ok(()) };
    let tipo = Tipo {
        uid: String::new(),
        nombre: "Sesión".into(),
        duracion: 50,
        precio: 0,
        color: "#6A3FB0".into(),
        modalidad: Modalidad::Ambas, // no decían si llevaban sala
        prueba: String::new(),
        activo: true,
    };
    let json = serde_json::to_vec(&tipo).map_err(|_| Error::Cripto("formato"))?;
    let sobre = sobre::cifrar(llave, base::LLAVE, &json, &contexto("tipo", &uid));
    tx.execute("UPDATE tipo SET sobre = ?", [sobre])?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use jiff::civil::{date, time};
    use jiff::tz::TimeZone;

    use super::*;
    use crate::agenda::local;
    use crate::horario::{Horario, Regla};
    use crate::pacientes::Paciente;
    use crate::pruebas::{Agenda, agenda, codigo, lunes, sin_candados};

    fn abierto(desde: i8, hasta: i8) -> Horario {
        let reglas =
            (0..7).map(|dia| Regla { dia, desde: time(desde, 0, 0, 0), hasta: time(hasta, 0, 0, 0) });
        Horario { reglas: reglas.collect(), descanso: 0, festivos: true }
    }

    fn en_zona(a: &Agenda, zona: &str) -> TimeZone {
        let perfil = crate::perfil::Perfil { zona: zona.into(), ..a.b.perfil().unwrap() };
        a.b.guardar_perfil(&perfil).unwrap();
        perfil.zona()
    }

    fn todas(a: &Agenda) -> Vec<Cita> {
        a.b.citas(0, i64::MAX).unwrap()
    }

    // De aquí hasta el siguiente aviso, los casos de `backend/tests/scheduling/test_booking.py`, con sus horas y sus
    // códigos: la semana del lunes 2 de noviembre de 2026, abierta de 8 a 20.

    #[test]
    fn dura_lo_que_dice_su_tipo_y_empieza_solicitada() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        // Los segundos sueltos no cuentan.
        let uid = a.b.agendar(&a.pedido(lunes(0, 10, 0) + 42.seconds())).unwrap();
        let cita = a.b.cita(&uid).unwrap();
        assert_eq!(cita.fin - cita.inicio, 50 * 60);
        assert_eq!(local(cita.inicio, &TimeZone::UTC), date(2026, 11, 2).at(16, 0, 0, 0), "10:00 en CDMX");
        assert_eq!((cita.estado, cita.precio, cita.serie), (Estado::Solicitada, None, None));
    }

    #[test]
    fn fuera_del_horario_no_se_agenda() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        assert_eq!(a.choque(lunes(0, 7, 30)), "fuera_de_horario"); // antes de las 8
        assert_eq!(a.choque(lunes(0, 19, 30)), "fuera_de_horario"); // termina después de las 20
        assert_eq!(a.choque(lunes(0, 23, 30)), "fuera_de_horario"); // cruza la medianoche
        assert_eq!(a.choque(lunes(0, 19, 10)), "", "termina justo a las 20");
        a.b.guardar_horario(&Horario::default()).unwrap();
        assert_eq!(a.choque(lunes(1, 10, 0)), "fuera_de_horario", "sin horario no se agenda");
    }

    #[test]
    fn las_excepciones_bloquean_o_abren() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        a.b.agregar_excepcion(lunes(1, 0, 0), lunes(2, 0, 0), false).unwrap();
        assert_eq!(a.choque(lunes(1, 10, 0)), "fuera_de_horario"); // vacaciones
        assert_eq!(a.choque(lunes(2, 21, 0)), "fuera_de_horario");
        a.b.agregar_excepcion(lunes(2, 20, 0), lunes(2, 22, 0), true).unwrap();
        assert_eq!(a.choque(lunes(2, 21, 0)), ""); // horario extra
        // El bloqueo le gana al horario extra, y con quitarlo basta.
        a.b.agregar_excepcion(lunes(1, 9, 0), lunes(1, 12, 0), true).unwrap();
        assert_eq!(a.choque(lunes(1, 10, 0)), "fuera_de_horario");
        let bloqueo = a.b.excepciones_entre(0, i64::MAX).unwrap().into_iter().find(|e| !e.extra).unwrap();
        a.b.quitar_excepcion(&bloqueo.uid).unwrap();
        assert_eq!(a.choque(lunes(1, 10, 0)), "");
    }

    #[test]
    fn un_festivo_cierra_salvo_que_se_trabaje() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let festivo = lunes(14, 10, 0); // lunes 16 de noviembre de 2026, Revolución Mexicana
        a.b.guardar_horario(&Horario { festivos: false, ..abierto(8, 20) }).unwrap();
        assert_eq!(a.choque(festivo), "fuera_de_horario");
        assert_eq!(a.choque(lunes(13, 10, 0)), "", "el día anterior sí");
        a.b.agregar_excepcion(lunes(14, 9, 0), lunes(14, 12, 0), true).unwrap();
        assert_eq!(a.choque(festivo), "", "un horario extra abre el festivo");
        a.b.guardar_horario(&abierto(8, 20)).unwrap();
        assert_eq!(a.choque(lunes(14, 15, 0)), "", "trabaja los festivos");
        // De fábrica no se trabajan.
        assert!(Horario::default().cierra(festivo.date()) && !abierto(8, 20).cierra(festivo.date()));
    }

    #[test]
    fn el_horario_es_el_de_la_zona_del_perfil() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        en_zona(&a, "America/Tijuana");
        // Las 7:00 en Tijuana son las 9:00 en Ciudad de México.
        assert_eq!(a.choque(lunes(0, 7, 0)), "fuera_de_horario");
        let uid = a.b.agendar(&a.pedido(lunes(0, 9, 0))).unwrap();
        let cita = a.b.cita(&uid).unwrap();
        assert_eq!(local(cita.inicio, &TimeZone::UTC), date(2026, 11, 2).at(17, 0, 0, 0));
    }

    #[test]
    fn choca_la_sala_o_la_otra_cita() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        assert_eq!(a.choque(lunes(0, 10, 30)), "consultorio");
        let otra_sala = Pedido { sala: Some(&a.salas[1]), ..a.pedido(lunes(0, 10, 30)) };
        assert_eq!(codigo(a.b.agendar(&otra_sala)), "terapeuta");
        assert_eq!(a.choque(lunes(0, 9, 10)), "", "termina justo cuando empieza la otra");
        assert_eq!(a.choque(lunes(0, 10, 50)), "", "pegada: sí");
    }

    #[test]
    fn el_descanso_entre_citas_se_respeta() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        a.b.guardar_horario(&Horario { descanso: 10, ..abierto(8, 20) }).unwrap();
        a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        assert_eq!(a.choque(lunes(0, 10, 55)), "descanso");
        assert_eq!(a.choque(lunes(0, 9, 5)), "descanso"); // termina 9:55, la otra empieza 10:00
        assert_eq!(a.choque(lunes(0, 11, 0)), "");
    }

    #[test]
    fn cancelar_libera_la_hora_y_reactivar_revisa_otra_vez() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let primera = a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        a.b.marcar(&primera, Estado::Cancelada).unwrap();
        let segunda = a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        assert_eq!(codigo(a.b.marcar(&primera, Estado::Confirmada)), "consultorio");
        a.b.reagendar(&segunda, lunes(0, 12, 0), Some(&a.salas[0])).unwrap();
        a.b.marcar(&primera, Estado::Confirmada).unwrap();
        assert_eq!(a.b.cita(&primera).unwrap().estado, Estado::Confirmada);
    }

    #[test]
    fn la_sala_va_segun_la_modalidad() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let sin_sala = |dia, hora| Pedido { sala: None, ..a.pedido(lunes(dia, hora, 0)) };
        let en_linea = Pedido { tipo: &a.en_linea, ..a.pedido(lunes(0, 10, 0)) };
        assert_eq!(codigo(a.b.agendar(&sin_sala(0, 10))), "sala");
        assert_eq!(codigo(a.b.agendar(&en_linea)), "sala"); // en línea no lleva sala
        let uid = a.b.agendar(&Pedido { sala: None, ..en_linea }).unwrap();
        assert_eq!(a.b.cita(&uid).unwrap().sala, None);
        // Uno en ambas modalidades: con sala es presencial, sin sala es en línea.
        a.cambiar_tipo(|t| t.modalidad = Modalidad::Ambas);
        let uid = a.b.agendar(&a.pedido(lunes(1, 10, 0))).unwrap();
        assert_eq!(a.b.cita(&uid).unwrap().sala.as_ref(), Some(&a.salas[0]));
        let uid = a.b.agendar(&sin_sala(1, 12)).unwrap();
        assert_eq!(a.b.cita(&uid).unwrap().sala, None);
    }

    /// La garantía de verdad está en la base: con SQL directo tampoco entran dos citas encimadas.
    #[test]
    fn la_base_no_deja_encimar_dos_citas_ni_con_sql_directo() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let con = &a.b.con;
        let uid = a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        let luego = a.b.agendar(&a.pedido(lunes(0, 12, 0))).unwrap();
        let cancelada =
            a.b.agendar(&Pedido { sala: Some(&a.salas[1]), ..a.pedido(lunes(0, 14, 0)) }).unwrap();
        a.b.marcar(&cancelada, Estado::Cancelada).unwrap();
        let cita = a.b.cita(&uid).unwrap();
        let (paciente, tipo, [una, otra, _]) = (&cita.paciente, &cita.tipo, &a.salas);
        let (inicio, fin) = (cita.inicio + 600, cita.fin + 600);
        // Una cancelada en la misma sala y a la misma hora sí cabe.
        let fila = |uid: &str, sala: &str, estado: &str| {
            format!("('{uid}', '{paciente}', '{tipo}', '{sala}', NULL, {inicio}, {fin}, '{estado}', NULL)")
        };
        con.execute(&format!("INSERT INTO cita VALUES {}", fila("sobre", una, "cancelada")), []).unwrap();
        // Una activa a esa hora en otra sala, para moverla: solo cabe si alguien quitó antes los candados.
        let antes = todas(&a);
        for relaciones in ["ON", "OFF"] {
            con.execute_batch(&format!("PRAGMA foreign_keys={relaciones}")).unwrap();
            for sql in [
                // La misma sala, otra sala y sin sala.
                format!("INSERT INTO cita VALUES {}", fila("x", una, "solicitada")),
                format!("INSERT INTO cita VALUES {}", fila("x", otra, "confirmada")),
                format!(
                    "INSERT INTO cita SELECT 'x', '{paciente}', '{tipo}', NULL, NULL, {inicio}, {fin}, 'completada', 1"
                ),
                // Que abarque a la otra, o que quepa dentro de ella.
                format!(
                    "INSERT INTO cita SELECT 'x', paciente, tipo, sala, serie, inicio - 60, fin + 60, estado, precio FROM cita WHERE uid = '{uid}'"
                ),
                format!(
                    "INSERT INTO cita SELECT 'x', paciente, tipo, sala, serie, inicio + 60, fin - 60, estado, precio FROM cita WHERE uid = '{uid}'"
                ),
                format!("REPLACE INTO cita VALUES {}", fila("x", una, "solicitada")),
                format!("REPLACE INTO cita VALUES {}", fila(&luego, una, "solicitada")),
                format!("REPLACE INTO cita VALUES {}", fila(&uid, una, "solicitada")),
                format!("REPLACE INTO cita VALUES {}", fila("sobre", una, "solicitada")),
                format!(
                    "INSERT INTO cita VALUES {} ON CONFLICT DO UPDATE SET estado = 'solicitada'",
                    fila("sobre", una, "cancelada")
                ),
                format!("UPDATE cita SET inicio = {inicio}, fin = {fin} WHERE uid = '{luego}'"),
                format!("UPDATE OR REPLACE cita SET inicio = {inicio}, fin = {fin} WHERE uid = '{luego}'"),
                format!("UPDATE cita SET fin = {inicio} + 9000 WHERE uid = '{uid}'"),
                "UPDATE cita SET estado = 'confirmada' WHERE uid = 'sobre'".to_owned(),
                "UPDATE OR REPLACE cita SET estado = 'no_asistio' WHERE uid = 'sobre'".to_owned(),
                format!("UPDATE cita SET sala = '{una}', estado = 'solicitada' WHERE uid = 'sobre'"),
                // Tomar el lugar de otra, o pasarla a otra persona.
                format!("UPDATE OR REPLACE cita SET uid = '{uid}' WHERE uid = 'sobre'"),
                format!("UPDATE cita SET paciente = 'x' WHERE uid = '{uid}'"),
            ] {
                let error = con.execute(&sql, []).err().and_then(|e| e.sqlite_extended_error_code());
                assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
                assert_eq!(todas(&a), antes, "{sql}");
            }
        }
        for sql in [
            format!("UPDATE cita SET fin = inicio WHERE uid = '{luego}'"), // fin <= inicio
            format!("UPDATE cita SET estado = 'otro' WHERE uid = '{luego}'"),
            format!("UPDATE cita SET precio = 5 WHERE uid = '{luego}'"), // sin completarla no hay precio
        ] {
            let error = con.execute(&sql, []).err().and_then(|e| e.sqlite_extended_error_code());
            assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_CHECK), "{sql}");
        }
        assert!(con.prepare("SELECT rowid FROM cita").is_err(), "sin otra forma de reemplazar una fila");
        // Cambiar de sala una cita que no se encima sí se puede; una que ya se encimaba no pasa a la sala ocupada.
        con.execute("UPDATE cita SET sala = ? WHERE uid = ?", [otra, &luego]).unwrap();
        let candados: Vec<String> = {
            let mut c = con
                .prepare("SELECT sql FROM sqlite_schema WHERE type = 'trigger' AND tbl_name = 'cita'")
                .unwrap();
            c.query_map([], |f| f.get(0)).unwrap().collect::<Result<_, _>>().unwrap()
        };
        sin_candados(&a.b);
        con.execute(&format!("INSERT INTO cita VALUES {}", fila("vieja", otra, "solicitada")), []).unwrap();
        candados.iter().for_each(|sql| con.execute_batch(sql).unwrap());
        let mover = con.execute("UPDATE cita SET sala = ? WHERE uid = 'vieja'", [una]).unwrap_err();
        assert_eq!(mover.sqlite_extended_error_code(), Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER));
        // Lo que sí se puede con ella: cancelarla o moverla a una hora libre.
        a.b.reagendar("vieja", lunes(3, 10, 0), Some(una)).unwrap();
    }

    /// Su precio es lo que se debe: ni la hora, ni la sala, ni el estado, ni el precio cambian ya. Y ninguna se borra.
    #[test]
    fn una_completada_no_cambia_ni_se_borra_ni_con_sql_directo() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let hecha = a.b.agendar(&Pedido { estado: Estado::Completada, ..a.pedido(lunes(0, 10, 0)) }).unwrap();
        let otra = a.b.agendar(&a.pedido(lunes(0, 12, 0))).unwrap();
        let antes = todas(&a);
        let sala = &a.salas[1];
        for relaciones in ["ON", "OFF"] {
            a.b.con.execute_batch(&format!("PRAGMA foreign_keys={relaciones}")).unwrap();
            for cambio in [
                "uid = 'x'",
                &format!("uid = '{otra}'"),
                "paciente = 'x'",
                "tipo = 'x'",
                &format!("sala = '{sala}'"),
                "sala = NULL",
                "serie = 'x'",
                "inicio = inicio - 60",
                "fin = fin + 60",
                "estado = 'cancelada', precio = NULL",
                "estado = 'confirmada', precio = NULL",
                "precio = 1",
                "precio = precio",
            ] {
                for o in ["", "OR REPLACE", "OR IGNORE"] {
                    a.negado(&format!("UPDATE {o} cita SET {cambio} WHERE uid = '{hecha}'"));
                }
            }
            for sql in [
                format!(
                    "REPLACE INTO cita SELECT uid, paciente, tipo, sala, serie, inicio, fin, estado, 1 FROM cita WHERE uid = '{hecha}'"
                ),
                format!(
                    "INSERT INTO cita SELECT * FROM cita WHERE uid = '{hecha}' ON CONFLICT DO UPDATE SET precio = 1"
                ),
                format!("UPDATE OR REPLACE cita SET uid = '{hecha}' WHERE uid = '{otra}'"),
                format!("DELETE FROM cita WHERE uid = '{hecha}'"),
                format!("DELETE FROM cita WHERE uid = '{otra}'"),
                "DELETE FROM cita".to_owned(),
            ] {
                a.negado(&sql);
            }
            assert_eq!(todas(&a), antes);
        }
    }

    /// Con reservas al azar nunca quedan dos a la misma hora, y ninguna que cabía se rechaza.
    #[test]
    fn al_azar_nunca_se_enciman_dos_citas_activas() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let mut azar = 41_u32;
        let mut de = |tope: u32| {
            azar = azar.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            (azar >> 16) % tope
        };
        let (mut puestas, mut rechazos): (Vec<(i64, i64)>, _) = (vec![], 0);
        for _ in 0..400 {
            let (dia, cuarto, sala) = (de(7), 8 * 4 + de(11 * 4 + 1), de(3) as usize);
            let inicio = lunes(dia.into(), (cuarto / 4) as i8, (cuarto % 4 * 15) as i8);
            let hecho = a.b.agendar(&Pedido { sala: Some(&a.salas[sala]), ..a.pedido(inicio) });
            let desde = exacto(inicio, &a.b.perfil().unwrap().zona()).unwrap();
            let cabe = !puestas.iter().any(|(i, f)| *i < desde + 3000 && *f > desde);
            match hecho {
                Ok(_) => puestas.push((desde, desde + 3000)),
                Err(e) => {
                    rechazos += 1;
                    assert!(["consultorio", "terapeuta"].contains(&e.codigo()));
                }
            }
            assert_eq!(cabe, puestas.last() == Some(&(desde, desde + 3000)) && cabe);
        }
        assert!(puestas.len() > 30 && rechazos > 30);
        assert_eq!(todas(&a).len(), puestas.len());
    }

    // `test_series.py`.

    #[test]
    fn una_serie_conserva_la_hora_local_al_cambiar_el_horario() {
        // Los Ángeles, como en Monali, y Tijuana, que cambia igual. En marzo se adelanta y en noviembre se atrasa.
        for zona in ["America/Los_Angeles", "America/Tijuana"] {
            for (primera, utc) in
                [(date(2026, 2, 24), [18, 18, 17, 17]), (date(2026, 10, 20), [17, 17, 18, 18])]
            {
                let dir = tempfile::tempdir().unwrap();
                let a = agenda(dir.path());
                let zona = en_zona(&a, zona);
                let serie = a.b.agendar_serie(&a.pedido(primera.at(10, 0, 0, 0)), Cada::Semana, 4).unwrap();
                let citas = todas(&a);
                assert!(citas.iter().all(|c| c.serie.as_ref() == Some(&serie)));
                assert!(citas.iter().all(|c| local(c.inicio, &zona).time() == time(10, 0, 0, 0)));
                let horas: Vec<_> = citas.iter().map(|c| local(c.inicio, &TimeZone::UTC).hour()).collect();
                assert_eq!(horas, utc, "en UTC sí cambia");
            }
        }
    }

    #[test]
    fn una_hora_que_no_existe_ese_dia_se_rechaza() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        en_zona(&a, "America/Tijuana");
        a.b.agregar_excepcion(date(2026, 2, 1).at(0, 0, 0, 0), date(2026, 4, 1).at(0, 0, 0, 0), true)
            .unwrap();
        let pedido = a.pedido(date(2026, 3, 1).at(2, 30, 0, 0));
        let Err(Error::Serie(chocan)) = a.b.agendar_serie(&pedido, Cada::Semana, 3) else { panic!() };
        assert_eq!(chocan, [(date(2026, 3, 8), "hora_inexistente")]);
        assert!(todas(&a).is_empty(), "todo o nada");
        assert_eq!(a.choque(date(2026, 3, 8).at(2, 30, 0, 0)), "hora_inexistente");
        let uid = a.b.agendar(&pedido).unwrap();
        let mover = a.b.reagendar(&uid, date(2026, 3, 8).at(2, 0, 0, 0), Some(&a.salas[0]));
        assert_eq!(codigo(mover), "hora_inexistente");
    }

    #[test]
    fn una_serie_que_choca_no_agenda_ninguna_y_dice_todas_las_fechas() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        a.b.agendar(&a.pedido(lunes(14, 10, 0))).unwrap();
        let chocan = |cada, veces| match a.b.agendar_serie(&a.pedido(lunes(0, 10, 0)), cada, veces) {
            Err(Error::Serie(chocan)) => chocan,
            otro => panic!("{otro:?}"),
        };
        assert_eq!(chocan(Cada::Semana, 3), [(date(2026, 11, 16), "consultorio")]);
        a.b.agregar_excepcion(lunes(7, 0, 0), lunes(8, 0, 0), false).unwrap();
        let dos = [(date(2026, 11, 9), "fuera_de_horario"), (date(2026, 11, 16), "consultorio")];
        assert_eq!(chocan(Cada::Semana, 52), dos);
        assert_eq!(chocan(Cada::Quincena, 2), dos[1..]);
        assert_eq!(todas(&a).len(), 1);
        let nada = a.b.eventos(&Default::default(), 99).unwrap();
        assert!(nada.iter().all(|e| e.accion != "agenda.serie"));
    }

    #[test]
    fn una_serie_es_de_dos_a_cincuenta_y_dos_citas() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        for veces in [0, 1, 53, 60] {
            assert_eq!(codigo(a.b.agendar_serie(&a.pedido(lunes(0, 10, 0)), Cada::Semana, veces)), "regla");
        }
        a.b.agendar_serie(&a.pedido(lunes(0, 10, 0)), Cada::Semana, 52).unwrap();
        let citas = todas(&a);
        let zona = a.b.perfil().unwrap().zona();
        assert_eq!((citas.len(), local(citas[51].inicio, &zona)), (52, date(2027, 10, 25).at(10, 0, 0, 0)));
        // Una sin fecha posible no se cuelga.
        assert_eq!(
            codigo(a.b.agendar_serie(&a.pedido(date(9999, 12, 31).at(10, 0, 0, 0)), Cada::Mes, 2)),
            "fecha"
        );
    }

    /// Las fechas son las que da `dateutil` para `FREQ=…;COUNT=…`, que es lo que usa Monali.
    #[test]
    fn quincenal_y_mensual_caen_donde_en_monali() {
        let d = |anio, mes, dia| date(anio, mes, dia);
        assert_eq!(
            Cada::Quincena.fechas(d(2026, 12, 21), 3),
            [d(2026, 12, 21), d(2027, 1, 4), d(2027, 1, 18)]
        );
        assert_eq!(Cada::Mes.fechas(d(2026, 11, 15), 3), [d(2026, 11, 15), d(2026, 12, 15), d(2027, 1, 15)]);
        // El 31 se salta los meses que no lo tienen; el 29 de febrero solo falta en los años que no son bisiestos.
        let treinta_y_uno = [d(2026, 1, 31), d(2026, 3, 31), d(2026, 5, 31), d(2026, 7, 31), d(2026, 8, 31)];
        assert_eq!(Cada::Mes.fechas(d(2026, 1, 31), 5), treinta_y_uno);
        assert_eq!(Cada::Mes.fechas(d(2026, 1, 29), 2), [d(2026, 1, 29), d(2026, 3, 29)]);
        assert_eq!(Cada::Mes.fechas(d(2026, 1, 31), 52).len(), 52);
    }

    /// Como `test_series_api_and_cancel_future` y `test_cancelling_a_series_keeps_completed_ones`.
    #[test]
    fn cancelar_la_serie_quita_las_que_faltan_y_deja_las_completadas() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let pedido = Pedido { estado: Estado::Confirmada, ..a.pedido(lunes(0, 10, 0)) };
        let serie = a.b.agendar_serie(&pedido, Cada::Semana, 4).unwrap();
        let suelta = a.b.agendar(&a.pedido(lunes(21, 12, 0))).unwrap();
        let citas: Vec<_> = todas(&a).into_iter().filter(|c| c.serie.is_some()).collect();
        // La última se completó antes de su hora; la primera ya pasó sin marcarse.
        a.b.marcar(&citas[3].uid, Estado::Completada).unwrap();
        let ahora = citas[0].inicio + 7200;
        assert_eq!(a.b.cancelar_serie(&serie, ahora).unwrap(), 2);
        let estados: Vec<_> = citas.iter().map(|c| a.b.cita(&c.uid).unwrap().estado).collect();
        use Estado::{Cancelada, Completada, Confirmada, Solicitada};
        assert_eq!(estados, [Confirmada, Cancelada, Cancelada, Completada]);
        assert_eq!(a.b.cita(&suelta).unwrap().estado, Solicitada);
        assert_eq!(a.b.cancelar_serie(&serie, ahora).unwrap(), 0);
        assert_eq!(codigo(a.b.cancelar_serie("ninguna", 0)), "no_esta");
        let eventos = a.b.eventos(&Default::default(), 99).unwrap();
        assert_eq!(eventos.iter().filter(|e| e.accion == "agenda.serie").count(), 1);
    }

    // `test_api.py` y `test_precio_cita.py`.

    #[test]
    fn se_reagenda_se_cambia_de_sala_y_de_estado() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let uid = a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        let ver = || a.b.cita(&uid).unwrap();
        a.b.reagendar(&uid, lunes(0, 12, 0), Some(&a.salas[0])).unwrap();
        assert_eq!(local(ver().inicio, &TimeZone::UTC), date(2026, 11, 2).at(18, 0, 0, 0));
        assert_eq!(codigo(a.b.reagendar(&uid, lunes(0, 6, 0), Some(&a.salas[0]))), "fuera_de_horario");
        assert_eq!(codigo(a.b.reagendar(&uid, lunes(0, 12, 0), None)), "sala");
        assert_eq!(codigo(a.b.reagendar(&uid, lunes(0, 12, 0), Some("ninguna"))), "no_esta");
        // Consigo misma no choca.
        a.b.reagendar(&uid, lunes(0, 12, 10), Some(&a.salas[2])).unwrap();
        assert_eq!(ver().sala.as_ref(), Some(&a.salas[2]));
        for estado in [Estado::Confirmada, Estado::NoAsistio, Estado::Cancelada] {
            a.b.marcar(&uid, estado).unwrap();
            assert_eq!(ver().estado, estado);
        }
        let codigos = Estado::TODOS.map(Estado::codigo);
        assert_eq!(codigos, ["solicitada", "confirmada", "cancelada", "no_asistio", "completada"]);
        let eventos = a.b.eventos(&Default::default(), 99).unwrap();
        assert_eq!(eventos.iter().filter(|e| e.accion == "agenda.editar").count(), 5);
    }

    #[test]
    fn lo_que_no_existe_no_se_agenda() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let bueno = a.pedido(lunes(0, 10, 0));
        for malo in [
            Pedido { paciente: "nadie", ..bueno },
            Pedido { tipo: "ninguno", ..bueno },
            Pedido { sala: Some("ninguna"), ..bueno },
        ] {
            assert_eq!(codigo(a.b.agendar(&malo)), "no_esta");
        }
        a.cambiar_tipo(|t| t.activo = false);
        assert_eq!(codigo(a.b.agendar(&bueno)), "no_esta");
        assert_eq!(codigo(a.b.cita("ninguna")), "no_esta");
        assert_eq!(codigo(a.b.marcar("ninguna", Estado::Cancelada)), "no_esta");
    }

    /// Como `test_blocked_patient_appointments_disappear`: no se ve ni se agenda, pero su hora sigue ocupada.
    #[test]
    fn las_citas_de_alguien_bloqueado_desaparecen() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let serie = a.b.agendar_serie(&a.pedido(lunes(0, 10, 0)), Cada::Semana, 2).unwrap();
        let uid = todas(&a).remove(0).uid;
        let otro =
            a.b.guardar_paciente(&Paciente { uid: llaves::uid(), ..crate::pruebas::paciente() }).unwrap();
        a.b.bloquear_paciente(&a.paciente, "").unwrap();
        assert!(todas(&a).is_empty());
        let no_esta = [
            codigo(a.b.agendar(&a.pedido(lunes(1, 10, 0)))),
            codigo(a.b.cita(&uid)),
            codigo(a.b.marcar(&uid, Estado::Cancelada)),
            codigo(a.b.reagendar(&uid, lunes(1, 10, 0), Some(&a.salas[0]))),
            codigo(a.b.cancelar_serie(&serie, 0)),
        ];
        assert_eq!(no_esta, ["no_esta"; 5]);
        let suyo = Pedido { paciente: &otro.uid, ..a.pedido(lunes(0, 10, 0)) };
        assert_eq!(codigo(a.b.agendar(&suyo)), "consultorio");
        a.b.agendar(&Pedido { inicio: lunes(0, 11, 0), ..suyo }).unwrap();
    }

    #[test]
    fn completarla_congela_su_precio_y_ya_no_se_mueve() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let uid = a.b.agendar(&Pedido { estado: Estado::Confirmada, ..a.pedido(lunes(0, 10, 0)) }).unwrap();
        a.b.marcar(&uid, Estado::Completada).unwrap();
        // También una que se agenda ya completada, después de atenderla.
        let pasada =
            a.b.agendar(&Pedido { estado: Estado::Completada, ..a.pedido(lunes(1, 10, 0)) }).unwrap();
        a.cambiar_tipo(|t| t.precio = 95_000);
        let precios = [&uid, &pasada].map(|u| a.b.cita(u).unwrap().precio);
        assert_eq!(precios, [Some(80_000), Some(80_000)]);
        for cambio in [
            a.b.marcar(&uid, Estado::Cancelada),
            a.b.reagendar(&uid, lunes(0, 12, 0), Some(&a.salas[0])),
            a.b.reagendar(&uid, lunes(0, 10, 0), Some(&a.salas[2])),
        ] {
            assert_eq!(codigo(cambio), "completada");
        }
        assert_eq!(a.b.cita(&uid).unwrap().estado, Estado::Completada);
    }
}
