//! La agenda: el calendario, las citas y lo que hace falta para agendarlas (horario, tipos y consultorios).

use std::rc::Rc;

use jiff::ToSpan;
use jiff::civil::{Date, DateTime, Time};
use monali_nucleo::agenda::{self, carriles, dias_del_mes, instante, local, lunes};
use monali_nucleo::citas::{Cada, Cita, Estado, Pedido};
use monali_nucleo::horario::Regla;
use monali_nucleo::servicios::{Consultorio, Modalidad, PRUEBAS, Sala, Tipo};
use monali_nucleo::{Error, Resultado, dinero};
use slint::{Color, ComponentHandle, Model, ModelRc, SharedString};

use crate::expedientes::{Salida, fila};
use crate::{
    Acciones, App, Bloque, CitaAbierta, Confirmar, Datos, Dia, Fila, FormaCita, FormaLibre, FormaLugar,
    FormaRegla, FormaTipo, Pantalla, Sesion, Textos, VistaAgenda, modelo,
};

/// En el orden de `Textos.colores`: los de Monali.
const COLORES: [&str; 8] =
    ["#6A3FB0", "#8A63CF", "#C8962E", "#2D6A3E", "#3F5F8F", "#B5532F", "#A8467A", "#6B6475"];
/// En el orden de `Textos.repeticiones`, después de «No se repite».
const CADA: [Cada; 3] = [Cada::Semana, Cada::Quincena, Cada::Mes];
/// Cuántos pacientes se muestran al buscar de quién es la cita.
const HALLADOS: usize = 50;
const HORAS: (i32, i32) = (8, 21);

/// Hay algo escrito en la agenda, o un gasto, que no se ha guardado.
pub fn agenda_a_medias(datos: &Datos<'_>) -> bool {
    matches!(datos.get_pantalla(), Pantalla::Agenda | Pantalla::Finanzas) && datos.get_agenda_tocada()
}

fn es_calendario(vista: VistaAgenda) -> bool {
    matches!(vista, VistaAgenda::Dia | VistaAgenda::Semana | VistaAgenda::Mes)
}

pub fn leer_fecha(texto: &str) -> Resultado<Date> {
    Date::strptime("%d/%m/%Y", texto.trim()).map_err(|_| Error::Dato("fecha"))
}

fn leer_hora(texto: &str) -> Resultado<Time> {
    Time::strptime("%H:%M", texto.trim()).map_err(|_| Error::Dato("hora"))
}

pub fn escribir_fecha(fecha: Date) -> String {
    fecha.strftime("%d/%m/%Y").to_string()
}

fn escribir_hora(hora: Time) -> String {
    format!("{}:{:02}", hora.hour(), hora.minute())
}

fn color(hex: &str) -> Color {
    let numero = u32::from_str_radix(hex.trim_start_matches('#'), 16).unwrap_or(0x006a_3fb0);
    Color::from_argb_encoded(0xff00_0000 | numero)
}

fn lugar_de<T: PartialEq>(lista: &[T], valor: &T) -> i32 {
    lista.iter().position(|v| v == valor).unwrap_or(0) as i32
}

fn textos(v: impl IntoIterator<Item = String>) -> ModelRc<SharedString> {
    modelo(v.into_iter().map(SharedString::from).collect())
}

impl Sesion {
    /// Vuelve a leer lo que se elige al agendar.
    fn leer_agenda(&mut self) -> Resultado<()> {
        self.tipos = self.boveda.tipos()?;
        self.consultorios = self.boveda.consultorios()?;
        Ok(())
    }

    fn tipo(&self, uid: &str) -> Option<&Tipo> {
        self.tipos.iter().find(|t| t.uid == uid)
    }

    /// «Consultorio · Sala», o nada si va en línea.
    fn nombre_de_sala(&self, uid: Option<&str>) -> String {
        let salas = self.consultorios.iter().flat_map(|c| c.salas.iter().map(move |s| (c, s)));
        let sala = salas.into_iter().find(|(_, s)| Some(&*s.uid) == uid);
        sala.map(|(c, s)| format!("{} · {}", c.nombre, s.nombre)).unwrap_or_default()
    }

    /// Los tipos que se ofrecen al agendar, en el orden en que se ven.
    fn ofrecidos(&self) -> impl Iterator<Item = &Tipo> {
        self.tipos.iter().filter(|t| t.activo)
    }

    /// Dónde puede ser una cita de esta modalidad; `None` en la lista es en línea.
    fn mostrar_salas(&mut self, t: &Textos<'_>, datos: &Datos<'_>, modalidad: Modalidad) {
        self.salas = vec![];
        if modalidad != Modalidad::EnLinea {
            let todas = self.consultorios.iter().flat_map(|c| &c.salas);
            self.salas.extend(todas.map(|s| Some(s.uid.clone())));
        }
        if modalidad == Modalidad::Ambas {
            self.salas.push(None);
        }
        let en_linea = t.get_modalidades().row_data(1).unwrap_or_default();
        let nombre = |sala: &Option<String>| match sala {
            Some(uid) => self.nombre_de_sala(Some(uid)),
            None => en_linea.to_string(),
        };
        datos.set_salas(textos(self.salas.iter().map(nombre)));
        datos.set_sin_sala(modalidad == Modalidad::EnLinea);
    }

    fn sala_elegida(&self, f: &FormaCita) -> Option<&str> {
        self.salas.get(f.sala as usize)?.as_deref()
    }

    fn mostrar_calendario(&mut self, datos: &Datos<'_>, vista: VistaAgenda) -> Resultado<()> {
        self.leer_agenda()?;
        self.calendario = vista;
        let (zona, horario) = (self.boveda.perfil()?.zona(), self.boveda.horario()?);
        let hoy = agenda::hoy(&zona);
        let dias = match vista {
            VistaAgenda::Dia => vec![self.dia],
            VistaAgenda::Mes => dias_del_mes(self.dia),
            _ => lunes(self.dia).series(1.day()).take(7).collect(),
        };
        let fin = dias.last().map_or(self.dia, |d| *d + 1.day());
        let citas = self.boveda.citas(instante(dias[0], 0, 0, &zona), instante(fin, 0, 0, &zona))?;
        let mut bloques: Vec<Bloque> = vec![];
        let mut por_dia = vec![0; dias.len()];
        let (mut primera, mut ultima) = HORAS;
        for (i, dia) in dias.iter().enumerate() {
            let suyas: Vec<_> = citas.iter().filter(|c| local(c.inicio, &zona).date() == *dia).collect();
            por_dia[i] = suyas.iter().filter(|c| c.estado != Estado::Cancelada).count() as i32;
            // Lo que pase de la medianoche se ve cortado.
            let tramo = |c: &&Cita| {
                let minuto = agenda::lugar(c.inicio, &zona).1;
                (minuto, (minuto + ((c.fin - c.inicio) / 60) as i32).min(24 * 60))
            };
            let tramos: Vec<_> = suyas.iter().map(tramo).collect();
            for ((c, (inicio, fin)), (carril, carriles)) in suyas.iter().zip(&tramos).zip(carriles(&tramos)) {
                primera = primera.min(inicio / 60);
                ultima = ultima.max((fin + 59) / 60);
                bloques.push(Bloque {
                    uid: (&c.uid).into(),
                    nombre: self.nombre_de(&c.paciente).into(),
                    dia: i as i32,
                    minuto: *inicio,
                    duracion: fin - inicio,
                    hora: format!("{}:{:02}", inicio / 60, inicio % 60).into(),
                    estado: c.estado as i32,
                    color: color(self.tipo(&c.tipo).map_or("", |t| &t.color)),
                    carril,
                    carriles,
                });
            }
        }
        let dia = |(d, citas): (&Date, i32)| Dia {
            semana: d.weekday().to_monday_zero_offset().into(),
            numero: d.day().into(),
            mes: d.month().into(),
            anio: d.year().into(),
            hoy: *d == hoy,
            fuera: d.month() != self.dia.month(),
            festivo: horario.cierra(*d),
            citas,
        };
        // La que se acaba de abrir, o la primera.
        let abierta = datos.get_cita().uid;
        datos.set_cita_marcada(bloques.iter().position(|b| b.uid == abierta).unwrap_or(0) as i32);
        datos.set_dia_marcado(lugar_de(&dias, &self.dia));
        datos.set_agenda_dia(dia((&self.dia, 0)));
        datos.set_dias(modelo(dias.iter().zip(por_dia).map(dia).collect()));
        datos.set_primera_hora(primera);
        datos.set_ultima_hora(ultima);
        datos.set_citas(modelo(bloques));
        let sin_horario = horario.reglas.is_empty() && !self.boveda.excepciones()?.iter().any(|e| e.extra);
        let sin_tipo = self.ofrecidos().next().is_none();
        datos.set_agenda_falta(if sin_horario { 1 } else { 2 * i32::from(sin_tipo) });
        Ok(())
    }

    fn mostrar_cita(&mut self, datos: &Datos<'_>, uid: &str) -> Resultado<()> {
        let c = self.boveda.cita(uid)?;
        self.leer_agenda()?;
        let zona = self.boveda.perfil()?.zona();
        let (inicio, fin) = (local(c.inicio, &zona), local(c.fin, &zona));
        let tipo = self.tipo(&c.tipo);
        let paciente = self.pacientes.iter().find(|p| p.uid == c.paciente);
        datos.set_cita(CitaAbierta {
            uid: uid.into(),
            nombre: self.nombre_de(&c.paciente).into(),
            semana: inicio.weekday().to_monday_zero_offset().into(),
            numero: inicio.day().into(),
            mes: inicio.month().into(),
            anio: inicio.year().into(),
            horas: format!("{}–{}", escribir_hora(inicio.time()), escribir_hora(fin.time())).into(),
            tipo: tipo.map_or("", |t| &t.nombre).into(),
            sala: self.nombre_de_sala(c.sala.as_deref()).into(),
            // El enlace es del paciente, y solo sirve en línea.
            liga: paciente.filter(|_| c.sala.is_none()).map_or("", |p| &p.liga).into(),
            estado: c.estado as i32,
            serie: c.serie.is_some(),
            paciente: c.paciente.into(),
        });
        self.mostrar_cuenta(datos, uid)?;
        // Al volver, el calendario está en su fecha.
        self.dia = inicio.date();
        Ok(())
    }

    fn mostrar_horario(&mut self, datos: &Datos<'_>) -> Resultado<()> {
        let horario = self.boveda.horario()?;
        let filas = horario.reglas.iter().enumerate().map(|(i, r)| Fila {
            uid: i.to_string().into(),
            detalle: format!("{}–{}", escribir_hora(r.desde), escribir_hora(r.hasta)).into(),
            numero: r.dia.into(),
            ..Fila::default()
        });
        datos.set_reglas(modelo(filas.collect()));
        // Lo que se esté escribiendo no se pierde al quitar otra cosa.
        if datos.get_vista_agenda() != VistaAgenda::Horario {
            datos.set_forma_regla(FormaRegla { dia: 0, desde: "9:00".into(), hasta: "18:00".into() });
        }
        datos.set_descanso(horario.descanso.to_string().into());
        datos.set_festivos(horario.festivos);
        Ok(())
    }

    fn mostrar_excepciones(&mut self, datos: &Datos<'_>) -> Resultado<()> {
        let zona = self.boveda.perfil()?.zona();
        let filas = self.boveda.excepciones()?.into_iter().map(|e| {
            let cuando = |segundos| {
                let t = local(segundos, &zona);
                format!("{} {}", escribir_fecha(t.date()), escribir_hora(t.time()))
            };
            let detalle = format!("{} – {}", cuando(e.inicio), cuando(e.fin)).into();
            Fila { uid: e.uid.into(), detalle, numero: e.extra.into(), ..Fila::default() }
        });
        datos.set_excepciones(modelo(filas.collect()));
        if datos.get_vista_agenda() != VistaAgenda::Libres {
            datos.set_forma_libre(FormaLibre::default());
        }
        Ok(())
    }

    fn mostrar_tipos(&mut self, datos: &Datos<'_>) -> Resultado<()> {
        self.leer_agenda()?;
        let filas = self.tipos.iter().map(|t| Fila {
            uid: (&t.uid).into(),
            nombre: (&t.nombre).into(),
            detalle: format!("{} min · ${}", t.duracion, dinero::monto(t.precio)).into(),
            numero: t.modalidad as i32 + 4 * i32::from(!t.activo),
            alerta: false,
        });
        datos.set_tipos(modelo(filas.collect()));
        Ok(())
    }

    fn mostrar_lugares(&mut self, datos: &Datos<'_>) -> Resultado<()> {
        self.leer_agenda()?;
        let mut filas = vec![];
        for c in &self.consultorios {
            let detalle = (&c.direccion).into();
            filas.push(Fila { uid: (&c.uid).into(), nombre: (&c.nombre).into(), detalle, ..Fila::default() });
            filas.extend(c.salas.iter().map(|s| Fila {
                uid: (&s.uid).into(),
                nombre: (&s.nombre).into(),
                numero: 1,
                ..Fila::default()
            }));
        }
        datos.set_lugares(modelo(filas));
        Ok(())
    }

    fn mostrar_agenda(&mut self, datos: &Datos<'_>, vista: VistaAgenda) -> Resultado<()> {
        match vista {
            _ if es_calendario(vista) => self.mostrar_calendario(datos, vista)?,
            VistaAgenda::Horario => self.mostrar_horario(datos)?,
            VistaAgenda::Libres => self.mostrar_excepciones(datos)?,
            VistaAgenda::Tipos => self.mostrar_tipos(datos)?,
            VistaAgenda::Lugares => self.mostrar_lugares(datos)?,
            _ => {}
        }
        poner_vista(datos, vista);
        Ok(())
    }

    fn mostrar_candidatos(&self, datos: &Datos<'_>, buscado: &str) {
        let activos = self.pacientes.iter().filter(|p| p.archivado.is_none() && p.coincide(buscado));
        datos.set_candidatos(modelo(activos.take(HALLADOS).map(fila).collect()));
    }

    /// Una fecha y una hora escritas, y la sala elegida.
    fn cuando(f: &FormaCita) -> Resultado<DateTime> {
        Ok(leer_fecha(&f.fecha)?.to_datetime(leer_hora(&f.hora)?))
    }
}

/// Cambia de vista sin nada pendiente en ella.
pub fn poner_vista(datos: &Datos<'_>, vista: VistaAgenda) {
    datos.set_agenda_tocada(false);
    datos.set_choques(ModelRc::default());
    datos.set_confirmar(Confirmar::Nada);
    datos.set_aviso("".into());
    datos.set_vista_agenda(vista);
}

impl App {
    /// Entra a la agenda, o vuelve al calendario que se estaba viendo.
    pub fn volver_a_agenda(&self) {
        let vista = self.sesion.borrow().as_ref().map(|s| s.calendario);
        if let Some(vista) = vista {
            self.ver_agenda(vista);
        }
    }

    pub fn ver_agenda(&self, vista: VistaAgenda) {
        if self.puede_salir(Salida::Agenda(vista)) {
            self.con(|datos, s| s.mostrar_agenda(datos, vista));
        }
    }

    fn periodo(&self, cambio: i32) {
        self.con(|datos, s| {
            s.dia = match (cambio, s.calendario) {
                (0, _) => agenda::hoy(&s.boveda.perfil()?.zona()),
                (n, VistaAgenda::Dia) => s.dia + i64::from(n).days(),
                (n, VistaAgenda::Mes) => s.dia + i64::from(n).months(),
                (n, _) => s.dia + (7 * i64::from(n)).days(),
            };
            let vista = s.calendario;
            datos.set_cita(CitaAbierta::default());
            s.mostrar_agenda(datos, vista)
        });
    }

    fn ver_dia(&self, lugar: i32) {
        self.con(|datos, s| {
            let Some(d) = datos.get_dias().row_data(lugar as usize) else { return Ok(()) };
            s.dia = Date::new(d.anio as i16, d.mes as i8, d.numero as i8).unwrap_or(s.dia);
            s.mostrar_agenda(datos, VistaAgenda::Dia)
        });
    }

    pub fn abrir_cita(&self, uid: &str) {
        if self.puede_salir(Salida::Cita(uid.into())) {
            self.con(|datos, s| {
                s.mostrar_cita(datos, uid)?;
                poner_vista(datos, VistaAgenda::Cita);
                Ok(())
            });
        }
    }

    fn nueva_cita(&self) {
        self.con(|datos, s| {
            s.mostrar_candidatos(datos, "");
            poner_vista(datos, VistaAgenda::Paciente);
            Ok(())
        });
    }

    fn elegir_para_cita(&self, uid: &str) {
        self.con_textos(|t, datos, s| {
            let modalidad = s.ofrecidos().next().map(|t| t.modalidad).unwrap_or_default();
            let tipos = s
                .ofrecidos()
                .map(|t| format!("{} · {} min · ${}", t.nombre, t.duracion, dinero::monto(t.precio)));
            datos.set_tipos_cita(textos(tipos));
            s.mostrar_salas(t, datos, modalidad);
            datos.set_forma_cita(FormaCita {
                paciente: uid.into(),
                nombre: s.nombre_de(uid).into(),
                fecha: escribir_fecha(s.dia).into(),
                veces: "10".into(),
                confirmada: true,
                ..FormaCita::default()
            });
            poner_vista(datos, VistaAgenda::Nueva);
            Ok(())
        });
    }

    /// Cambió el tipo: con él, las salas que se ofrecen.
    fn elegir_tipo(&self) {
        self.con_textos(|t, datos, s| {
            let f = datos.get_forma_cita();
            let modalidad = s.ofrecidos().nth(f.tipo as usize).map(|t| t.modalidad).unwrap_or_default();
            s.mostrar_salas(t, datos, modalidad);
            datos.set_forma_cita(FormaCita { sala: 0, ..f });
            Ok(())
        });
    }

    fn agendar(&self) {
        let mut aviso = "cita";
        let bien = self.con(|datos, s| {
            datos.set_aviso("".into());
            let f = datos.get_forma_cita();
            let inicio = Sesion::cuando(&f)?;
            let tipo = s.ofrecidos().nth(f.tipo as usize).ok_or(Error::NoEsta)?;
            let estado = if f.confirmada { Estado::Confirmada } else { Estado::Solicitada };
            let pedido =
                Pedido { paciente: &f.paciente, tipo: &tipo.uid, sala: s.sala_elegida(&f), inicio, estado };
            let hecha = if let Some(cada) = CADA.get((f.repetir as usize).wrapping_sub(1)) {
                let veces = f.veces.trim().parse().map_err(|_| Error::Dato("regla"))?;
                datos.set_numero(veces as i32);
                aviso = "serie";
                s.boveda.agendar_serie(&pedido, *cada, veces).map(|_| String::new())
            } else {
                s.boveda.agendar(&pedido)
            };
            if let Err(Error::Serie(fechas)) = &hecha {
                let filas = fechas.iter().map(|(fecha, codigo)| Fila {
                    nombre: escribir_fecha(*fecha).into(),
                    detalle: (*codigo).into(),
                    ..Fila::default()
                });
                datos.set_choques(modelo(filas.collect()));
            }
            // Al llegar al calendario, la nueva queda marcada.
            datos.set_cita(CitaAbierta { uid: hecha?.into(), ..CitaAbierta::default() });
            s.dia = inicio.date();
            s.mostrar_agenda(datos, VistaAgenda::Dia)
        });
        if bien {
            self.avisar(aviso);
        }
    }

    fn corregir_serie(&self) {
        self.con(|datos, _| {
            datos.set_choques(ModelRc::default());
            Ok(())
        });
    }

    fn mover_cita(&self) {
        self.con_textos(|t, datos, s| {
            let c = s.boveda.cita(&datos.get_cita().uid)?;
            let inicio = local(c.inicio, &s.boveda.perfil()?.zona());
            let modalidad = s.tipo(&c.tipo).map(|t| t.modalidad).unwrap_or_default();
            s.mostrar_salas(t, datos, modalidad);
            datos.set_forma_cita(FormaCita {
                fecha: escribir_fecha(inicio.date()).into(),
                hora: escribir_hora(inicio.time()).into(),
                sala: lugar_de(&s.salas, &c.sala),
                ..FormaCita::default()
            });
            poner_vista(datos, VistaAgenda::Mover);
            Ok(())
        });
    }

    /// Hace algo con la cita abierta y la vuelve a mostrar.
    fn con_la_cita(&self, aviso: &str, f: impl FnOnce(&Datos<'_>, &Sesion, &str) -> Resultado<()>) {
        let bien = self.con(|datos, s| {
            datos.set_confirmar(Confirmar::Nada);
            let uid = datos.get_cita().uid;
            f(datos, s, &uid)?;
            s.mostrar_cita(datos, &uid)?;
            poner_vista(datos, VistaAgenda::Cita);
            Ok(())
        });
        if bien {
            self.avisar(aviso);
        } else {
            self.avisar(""); // el de antes ya no viene al caso
        }
    }

    fn guardar_movida(&self) {
        self.con_la_cita("movida", |datos, s, uid| {
            let f = datos.get_forma_cita();
            s.boveda.reagendar(uid, Sesion::cuando(&f)?, s.sala_elegida(&f))
        });
    }

    fn marcar_cita(&self, estado: i32) {
        let estado = Estado::TODOS.get(estado as usize).copied().unwrap_or_default();
        let aviso = match estado {
            Estado::Completada => "atendida",
            _ => estado.codigo(),
        };
        self.con_la_cita(aviso, |_, s, uid| s.boveda.marcar(uid, estado));
    }

    fn cancelar_serie(&self) {
        self.con_la_cita("serie_cancelada", |datos, s, uid| {
            let serie = s.boveda.cita(uid)?.serie.ok_or(Error::NoEsta)?;
            let canceladas = s.boveda.cancelar_serie(&serie, jiff::Timestamp::now().as_second())?;
            datos.set_numero(canceladas as i32);
            Ok(())
        });
    }

    /// Guarda algo de la configuración y muestra esa vista otra vez.
    fn configurar(
        &self,
        aviso: &str,
        vista: VistaAgenda,
        f: impl FnOnce(&Datos<'_>, &Sesion) -> Resultado<()>,
    ) -> bool {
        let bien = self.con(|datos, s| {
            datos.set_aviso("".into());
            datos.set_confirmar(Confirmar::Nada);
            f(datos, s)?;
            s.mostrar_agenda(datos, vista)
        });
        if bien {
            self.avisar(aviso);
        }
        bien
    }

    /// Lo que se escribía en la misma vista sigue ahí, y sigue contando como un cambio sin guardar.
    fn sin_tocar(&self, f: impl FnOnce() -> bool) -> bool {
        let mut tocada = false;
        self.datos(|_, d| tocada = d.get_agenda_tocada());
        let bien = f();
        self.datos(|_, d| d.set_agenda_tocada(tocada));
        bien
    }

    fn cambiar_horario(
        &self,
        f: impl FnOnce(&Datos<'_>, &mut monali_nucleo::horario::Horario) -> Resultado<()>,
    ) -> bool {
        self.configurar("horario", VistaAgenda::Horario, |datos, s| {
            let mut horario = s.boveda.horario()?;
            // El descanso se guarda con lo demás: así no se pierde si se escribió antes de tocar otra cosa.
            horario.descanso =
                datos.get_descanso().trim().parse().map_err(|_| Error::Dato("descanso_minutos"))?;
            f(datos, &mut horario)?;
            s.boveda.guardar_horario(&horario)
        })
    }

    fn agregar_regla(&self) {
        self.cambiar_horario(|datos, horario| {
            let f = datos.get_forma_regla();
            let (desde, hasta) = (leer_hora(&f.desde)?, leer_hora(&f.hasta)?);
            // En el orden de `Textos.dias-regla`: primero, de lunes a viernes.
            let dias = if f.dia == 0 { 0..5 } else { f.dia as i8 - 1..f.dia as i8 };
            let nuevas = dias.map(|dia| Regla { dia, desde, hasta });
            nuevas.for_each(|r| {
                if !horario.reglas.contains(&r) {
                    horario.reglas.push(r)
                }
            });
            Ok(())
        });
    }

    fn quitar_regla(&self, lugar: i32) {
        self.sin_tocar(|| {
            self.cambiar_horario(|_, horario| {
                if (lugar as usize) < horario.reglas.len() {
                    horario.reglas.remove(lugar as usize);
                }
                Ok(())
            })
        });
    }

    fn guardar_descanso(&self) {
        self.cambiar_horario(|_, _| Ok(()));
    }

    fn trabajar_festivos(&self, si: bool) {
        let bien = self.sin_tocar(|| {
            self.cambiar_horario(|_, horario| {
                horario.festivos = si;
                Ok(())
            })
        });
        if !bien {
            self.datos(|_, d| d.set_festivos(!si)); // la casilla vuelve a decir lo que hay
        }
    }

    fn agregar_excepcion(&self) {
        self.configurar("excepcion", VistaAgenda::Libres, |datos, s| {
            let f = datos.get_forma_libre();
            let extra = f.clase == 1;
            let primero = leer_fecha(&f.desde_fecha)?;
            let ultimo = if f.hasta_fecha.trim().is_empty() { primero } else { leer_fecha(&f.hasta_fecha)? };
            let sin_horas = f.desde_hora.trim().is_empty() && f.hasta_hora.trim().is_empty();
            let (desde, hasta) = if sin_horas && !extra {
                // Hasta que empieza el día siguiente.
                let siguiente = ultimo.checked_add(1.day()).map_err(|_| Error::Dato("fecha"))?;
                (primero.to_datetime(Time::MIN), siguiente.to_datetime(Time::MIN))
            } else {
                (
                    primero.to_datetime(leer_hora(&f.desde_hora)?),
                    ultimo.to_datetime(leer_hora(&f.hasta_hora)?),
                )
            };
            s.boveda.agregar_excepcion(desde, hasta, extra)?;
            datos.set_forma_libre(FormaLibre::default());
            Ok(())
        });
    }

    fn quitar_excepcion(&self, uid: &str) {
        self.sin_tocar(|| {
            self.configurar("excepcion_quitada", VistaAgenda::Libres, |_, s| s.boveda.quitar_excepcion(uid))
        });
    }

    fn abrir_tipo(&self, uid: &str) {
        self.con(|datos, s| {
            let nuevo = FormaTipo { duracion: "50".into(), activo: true, ..FormaTipo::default() };
            datos.set_forma_tipo(s.tipo(uid).map_or(nuevo, |t| FormaTipo {
                uid: uid.into(),
                nombre: (&t.nombre).into(),
                duracion: t.duracion.to_string().into(),
                precio: dinero::monto(t.precio).into(),
                color: lugar_de(&COLORES, &t.color.to_uppercase().as_str()),
                modalidad: t.modalidad as i32,
                prueba: PRUEBAS.iter().position(|p| *p == t.prueba).map_or(0, |i| i as i32 + 1),
                activo: t.activo,
            }));
            poner_vista(datos, VistaAgenda::Tipo);
            Ok(())
        });
    }

    fn guardar_tipo(&self) {
        self.configurar("tipo", VistaAgenda::Tipos, |datos, s| {
            let f = datos.get_forma_tipo();
            let elegida = |i: i32| (i as usize).checked_sub(1).and_then(|i| PRUEBAS.get(i));
            s.boveda
                .guardar_tipo(&Tipo {
                    uid: f.uid.into(),
                    nombre: f.nombre.into(),
                    duracion: f.duracion.trim().parse().map_err(|_| Error::Dato("tipo_duracion"))?,
                    precio: dinero::centavos(&f.precio).ok_or(Error::Dato("precio"))?,
                    color: COLORES.get(f.color as usize).copied().unwrap_or(COLORES[0]).into(),
                    modalidad: Modalidad::TODAS.get(f.modalidad as usize).copied().unwrap_or_default(),
                    prueba: elegida(f.prueba).copied().unwrap_or("").into(),
                    activo: f.activo,
                })
                .map(drop)
        });
    }

    fn abrir_lugar(&self, uid: &str) {
        self.con(|datos, s| {
            let mut f = FormaLugar::default();
            for c in &s.consultorios {
                if c.uid == uid {
                    let (nombre, direccion) = ((&c.nombre).into(), (&c.direccion).into());
                    f = FormaLugar { uid: uid.into(), de: "".into(), nombre, direccion };
                } else if let Some(sala) = c.salas.iter().find(|s| s.uid == uid) {
                    let (de, nombre) = ((&c.uid).into(), (&sala.nombre).into());
                    f = FormaLugar { uid: uid.into(), de, nombre, ..f };
                }
            }
            datos.set_forma_lugar(f);
            poner_vista(datos, VistaAgenda::Lugar);
            Ok(())
        });
    }

    /// Una sala en el consultorio que se está viendo. Lo que se le haya cambiado se guarda antes.
    fn nueva_sala(&self) {
        self.con(|datos, s| {
            datos.set_aviso("".into());
            let f = datos.get_forma_lugar();
            if datos.get_agenda_tocada() {
                s.boveda.guardar_consultorio(&consultorio(&f))?;
            }
            datos.set_forma_lugar(FormaLugar { de: f.uid, ..FormaLugar::default() });
            poner_vista(datos, VistaAgenda::Lugar);
            Ok(())
        });
    }

    fn guardar_lugar(&self) {
        let de_sala =
            self.ventana.upgrade().is_some_and(|v| !v.global::<Datos>().get_forma_lugar().de.is_empty());
        self.configurar(if de_sala { "sala" } else { "lugar" }, VistaAgenda::Lugares, |datos, s| {
            let f = datos.get_forma_lugar();
            if de_sala {
                let sala = Sala { uid: f.uid.into(), nombre: f.nombre.into() };
                s.boveda.guardar_sala(&f.de, &sala).map(drop)
            } else {
                s.boveda.guardar_consultorio(&consultorio(&f)).map(drop)
            }
        });
    }

    fn borrar_lugar(&self) {
        self.configurar("borrado", VistaAgenda::Lugares, |datos, s| {
            let f = datos.get_forma_lugar();
            if f.de.is_empty() { s.boveda.borrar_consultorio(&f.uid) } else { s.boveda.borrar_sala(&f.uid) }
        });
    }

    /// Quita de la ventana todo lo de la agenda.
    pub fn vaciar_agenda(datos: &Datos<'_>) {
        for renglones in [
            Datos::set_choques,
            Datos::set_reglas,
            Datos::set_excepciones,
            Datos::set_tipos,
            Datos::set_lugares,
        ] {
            renglones(datos, ModelRc::default());
        }
        datos.set_citas(ModelRc::default());
        datos.set_dias(ModelRc::default());
        datos.set_tipos_cita(ModelRc::default());
        datos.set_salas(ModelRc::default());
        datos.set_cita(CitaAbierta::default());
        datos.set_forma_cita(FormaCita::default());
        datos.set_forma_tipo(FormaTipo::default());
        datos.set_forma_lugar(FormaLugar::default());
        datos.set_forma_libre(FormaLibre::default());
        datos.set_forma_regla(FormaRegla::default());
        datos.set_descanso("".into());
        crate::dinero::vaciar(datos);
        datos.set_agenda_tocada(false);
        datos.set_vista_agenda(VistaAgenda::Semana);
    }
}

fn consultorio(f: &FormaLugar) -> Consultorio {
    let (uid, nombre, direccion) = ((&f.uid).into(), (&f.nombre).into(), (&f.direccion).into());
    Consultorio { uid, nombre, direccion, ..Consultorio::default() }
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_ver_agenda, |app, vista| app.ver_agenda(vista));
    al!(on_volver_a_agenda, |app| app.volver_a_agenda());
    al!(on_periodo, |app, cambio| app.periodo(cambio));
    al!(on_ver_dia, |app, lugar| app.ver_dia(lugar));
    al!(on_abrir_cita, |app, uid| app.abrir_cita(&uid));
    al!(on_nueva_cita, |app| app.nueva_cita());
    al!(on_buscar_para_cita, |app, buscado| {
        app.con(|datos, s| {
            s.mostrar_candidatos(datos, &buscado);
            Ok(())
        });
    });
    al!(on_elegir_para_cita, |app, uid| app.elegir_para_cita(&uid));
    al!(on_elegir_tipo, |app| app.elegir_tipo());
    al!(on_agendar, |app| app.agendar());
    al!(on_corregir_serie, |app| app.corregir_serie());
    al!(on_mover_cita, |app| app.mover_cita());
    al!(on_guardar_movida, |app| app.guardar_movida());
    al!(on_marcar_cita, |app, estado| app.marcar_cita(estado));
    al!(on_cancelar_serie, |app| app.cancelar_serie());
    al!(on_agregar_regla, |app| app.agregar_regla());
    al!(on_quitar_regla, |app, lugar| app.quitar_regla(lugar));
    al!(on_guardar_descanso, |app| app.guardar_descanso());
    al!(on_trabajar_festivos, |app, si| app.trabajar_festivos(si));
    al!(on_agregar_excepcion, |app| app.agregar_excepcion());
    al!(on_quitar_excepcion, |app, uid| app.quitar_excepcion(&uid));
    al!(on_abrir_tipo, |app, uid| app.abrir_tipo(&uid));
    al!(on_guardar_tipo, |app| app.guardar_tipo());
    al!(on_abrir_lugar, |app, uid| app.abrir_lugar(&uid));
    al!(on_nueva_sala, |app| app.nueva_sala());
    al!(on_guardar_lugar, |app| app.guardar_lugar());
    al!(on_borrar_lugar, |app| app.borrar_lugar());
}
