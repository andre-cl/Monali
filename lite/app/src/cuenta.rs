//! Lo que no es clínico: la cuenta, la llave de recuperación, el perfil, el bloqueo, la bitácora y los
//! respaldos.

use std::path::Path;
use std::time::{Duration, Instant, SystemTime};

use jiff::civil::Date;
use jiff::tz::TimeZone;
use jiff::{Timestamp, ToSpan};
use monali_nucleo::base::{Boveda, Entrada};
use monali_nucleo::bitacora::{Accion, Estado, Filtro};
use monali_nucleo::{Error, Resultado, clave, llaves, pdf, perfil, recuperacion, respaldo};
use slint::{ComponentHandle, ModelRc, SharedString};
use zeroize::Zeroizing;

use crate::{Acciones, Ajustes, App, Datos, Pantalla, Perfil, Suceso, Textos, Ventana, modelo};

type Llave = Zeroizing<[u8; 32]>;

/// Los minutos y los números de las listas de `Textos`, en el mismo orden.
const BLOQUEOS: [u32; 6] = [5, 10, 15, 30, 60, 0];
const CONSERVAR: [u32; 4] = [5, 14, 30, 60];
/// Lo que va antes del punto en cada acción de la bitácora.
pub const GRUPOS: [&str; 16] = [
    "",
    "auth",
    "cuenta",
    "pacientes",
    "expedientes",
    "tareas",
    "notas",
    "plantillas",
    "agenda",
    "consultorios",
    "salas",
    "pago",
    "gasto",
    "finanzas",
    "respaldo",
    "bitacora",
];
const SUCESOS: u32 = 1000;
/// Entre dos vistazos al reloj pasan 5 segundos. Si pasó mucho más, la computadora estuvo suspendida.
const HUECO: Duration = Duration::from_secs(30);

/// Una llave de recuperación nueva que todavía no sirve: espera a que la persona pruebe que la guardó.
pub struct Tramite {
    kit: Llave,
    grupo: usize,
    guardado: bool,
    para: Para,
}

enum Para {
    Alta { perfil: perfil::Perfil, clave: Zeroizing<String> },
    Recuperar { usada: Llave, clave: Zeroizing<String> },
    Cambiar { actual: Zeroizing<String> },
}

pub enum Motivo {
    Persona,
    Inactividad,
    Suspension,
}

/// El lugar de `valor` en la lista; si no está, el del que viene de fábrica.
fn lugar(opciones: &[u32], valor: u32, de_fabrica: u32) -> i32 {
    let de = |valor| opciones.iter().position(|o| *o == valor);
    de(valor).or_else(|| de(de_fabrica)).unwrap_or(0) as i32
}

pub fn hora(milisegundos: i64, zona: &TimeZone) -> String {
    let momento = Timestamp::from_millisecond(milisegundos).unwrap_or_default();
    momento.to_zoned(zona.clone()).strftime("%d/%m/%Y %H:%M").to_string()
}

impl App {
    pub fn empezar(&self) {
        self.ir_a_acceso();
        self.actividad();
    }

    pub fn datos(&self, f: impl FnOnce(&Ventana, &Datos)) {
        if let Some(v) = self.ventana.upgrade() {
            f(&v, &v.global::<Datos>());
        }
    }

    /// Muestra el error, si lo hay.
    fn decir<T>(&self, resultado: Resultado<T>) -> Option<T> {
        let codigo = resultado.as_ref().err().map_or("", Error::codigo);
        self.datos(|_, d| {
            d.set_error(codigo.into());
            d.set_aviso("".into());
        });
        resultado.ok()
    }

    pub fn avisar(&self, codigo: &str) {
        self.datos(|_, d| d.set_aviso(codigo.into()));
    }

    /// La primera pantalla, sin nada de lo que se había escrito.
    pub fn ir_a_acceso(&self) {
        self.tramite.take();
        self.recuperada.take();
        self.archivo.take();
        self.datos(|_, d| {
            let hay = monali_nucleo::base::existe(&self.dir);
            d.set_hay_prototipo(monali_nucleo::base::hay_prototipo(&self.dir));
            d.set_archivo("".into());
            d.set_puntos(0);
            d.set_error("".into());
            d.set_aviso("".into());
            d.set_pantalla(if hay { Pantalla::Acceso } else { Pantalla::Alta });
        });
    }

    pub fn medir(&self, escrita: &str, nombre: &str) {
        let perfil = self.perfil_abierto();
        let conocidas = match &perfil {
            Some(p) => vec![p.nombre.as_str(), &p.cedula, &p.consultorio],
            None => vec![nombre],
        };
        let puntos = if escrita.is_empty() { 0 } else { clave::puntos(escrita, &conocidas) };
        self.datos(|_, d| d.set_puntos(puntos.into()));
    }

    fn perfil_abierto(&self) -> Option<perfil::Perfil> {
        let sesion = self.sesion.borrow();
        if let Some(s) = sesion.as_ref() {
            return s.boveda.perfil().ok();
        }
        self.recuperada.borrow().as_ref().and_then(|(b, _)| b.perfil().ok())
    }

    pub fn alta(&self, nombre: &str, escrita: &str, otra: &str) {
        let zona = perfil::zona_del_equipo();
        let nuevo =
            perfil::Perfil { nombre: nombre.into(), cedula: String::new(), consultorio: String::new(), zona };
        let revisado = nuevo.limpio().and_then(|p| {
            iguales(escrita, otra)?;
            clave::revisar(escrita, &[&p.nombre])?;
            Ok(p)
        });
        if let Some(perfil) = self.decir(revisado) {
            self.tramitar(Para::Alta { perfil, clave: Zeroizing::new(escrita.into()) });
        }
    }

    pub fn abrir(&self, escrita: &str) {
        self.entrar(Boveda::abrir(&self.dir, Entrada::Clave(escrita)));
    }

    pub fn abrir_con_kit(&self, texto: &str) {
        let abierta = recuperacion::leer(texto)
            .and_then(|kit| Ok((Boveda::abrir(&self.dir, Entrada::Kit(&kit))?, kit)));
        if let Some(abierta) = self.decir(abierta) {
            self.recuperada.replace(Some(abierta));
            self.datos(|_, d| {
                d.set_puntos(0);
                d.set_pantalla(Pantalla::ClaveNueva);
            });
        }
    }

    pub fn clave_nueva(&self, escrita: &str, otra: &str) {
        let Some(p) = self.perfil_abierto() else { return };
        let revisada = iguales(escrita, otra)
            .and_then(|()| clave::revisar(escrita, &[&p.nombre, &p.cedula, &p.consultorio]));
        let usada = self.recuperada.borrow().as_ref().map(|(_, kit)| kit.clone());
        if let (Some(()), Some(usada)) = (self.decir(revisada), usada) {
            self.tramitar(Para::Recuperar { usada, clave: Zeroizing::new(escrita.into()) });
        }
    }

    pub fn cambiar_kit(&self, actual: &str) {
        let bien = self.con(|_, s| s.boveda.comprobar(Entrada::Clave(actual)));
        if bien {
            self.tramitar(Para::Cambiar { actual: Zeroizing::new(actual.into()) });
        }
    }

    fn tramitar(&self, para: Para) {
        let kit = llaves::nueva();
        let grupo = usize::from(llaves::sal()[0]) % recuperacion::GRUPOS;
        self.datos(|_, d| {
            d.set_kit_reemplaza(!matches!(para, Para::Alta { .. }));
            d.set_kit_guardado(false);
            d.set_kit_grupo(grupo as i32 + 1);
            d.set_puntos(0);
            d.set_error("".into());
            d.set_aviso("".into());
            d.set_pantalla(Pantalla::Kit);
        });
        self.tramite.replace(Some(Tramite { kit, grupo, guardado: false, para }));
    }

    pub fn guardar_kit(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let t = v.global::<Textos>();
        let dialogo = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_file_name(t.get_kit_archivo())
            .add_filter("PDF", &["pdf"]);
        let ruta = dialogo.save_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.guardar_kit_en(&ruta);
        }
    }

    /// El PDF solo existe en la memoria hasta que se escribe donde la persona eligió.
    pub fn guardar_kit_en(&self, ruta: &Path) {
        let Some(v) = self.ventana.upgrade() else { return };
        let mut tramite = self.tramite.borrow_mut();
        let Some(t) = tramite.as_mut() else { return };
        let escrito = pdf::crear(pdf::Plantilla::Kit, &datos_kit(&v.global::<Textos>(), &t.kit))
            .and_then(|pdf| guardar_en(ruta, &Zeroizing::new(pdf)));
        if self.decir(escrito).is_some() {
            t.guardado = true;
            v.global::<Datos>().set_kit_guardado(true);
        }
    }

    /// La llave que la prueba no puede leer del PDF.
    #[cfg(test)]
    pub fn kit_en_tramite(&self) -> Option<String> {
        self.tramite.borrow().as_ref().map(|t| recuperacion::texto(&t.kit).to_string())
    }

    /// Hasta aquí no ha cambiado nada en el disco; si algo falla, se puede volver a intentar.
    pub fn confirmar_kit(&self, tecleado: &str) {
        let Some(t) = self.tramite.take() else { return };
        if !t.guardado || !recuperacion::es_el_grupo(&t.kit, t.grupo, tecleado) {
            self.tramite.replace(Some(t));
            self.datos(|_, d| d.set_error("grupo".into()));
            return;
        }
        let hecho = match &t.para {
            Para::Alta { perfil, clave } => {
                Boveda::crear(&self.dir, clave, &t.kit, perfil, &*self.testigo).map(|b| (Some(b), ""))
            }
            Para::Recuperar { usada, clave } => {
                self.recuperada.take().map_or(Err(Error::SinCuenta), |(b, k)| {
                    match b.cambiar(Entrada::Kit(usada), Some(clave), Some(&t.kit)) {
                        Ok(()) => Ok((Some(b), "recuperada")),
                        Err(e) => {
                            self.recuperada.replace(Some((b, k)));
                            Err(e)
                        }
                    }
                })
            }
            Para::Cambiar { actual } => match self.sesion.borrow().as_ref() {
                Some(s) => {
                    s.boveda.cambiar(Entrada::Clave(actual), None, Some(&t.kit)).map(|()| (None, "kit"))
                }
                None => Err(Error::SinCuenta),
            },
        };
        match hecho {
            Ok((Some(boveda), aviso)) => {
                self.entrar(Ok(boveda));
                self.avisar(aviso);
            }
            Ok((None, aviso)) => {
                self.ver_ajustes();
                self.avisar(aviso);
            }
            Err(e) => {
                self.tramite.replace(Some(t));
                self.datos(|_, d| d.set_error(e.codigo().into()));
            }
        }
    }

    /// Sale de un trámite a medias. Lo que había sigue igual.
    pub fn cancelar(&self) {
        self.decir(Ok(()));
        self.tramite.take();
        if self.sesion.borrow().is_some() {
            self.ver_ajustes();
        } else {
            self.ir_a_acceso();
        }
    }

    pub fn elegir_respaldo(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let t = v.global::<Textos>();
        let ruta = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_title(t.get_elige_respaldo())
            .add_filter(t.get_respaldo(), &[respaldo::EXTENSION])
            .pick_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.con_respaldo(&ruta);
        }
    }

    pub fn con_respaldo(&self, ruta: &Path) {
        self.decir(Ok(()));
        self.archivo.replace(Some(ruta.into()));
        let nombre = ruta.file_name().unwrap_or_default().to_string_lossy();
        self.datos(|_, d| d.set_archivo(nombre.as_ref().into()));
    }

    /// Lo escrito es la contraseña o, si tiene esa forma, la llave de recuperación.
    pub fn restaurar(&self, escrito: &str) {
        let ruta = self.archivo.borrow().clone();
        let restaurada = ruta.ok_or(Error::Respaldo("formato")).and_then(|ruta| {
            let kit = recuperacion::leer(escrito);
            let entrada = kit.as_ref().map_or(Entrada::Clave(escrito), |kit| Entrada::Kit(kit));
            let b = respaldo::restaurar(&ruta, &self.dir, entrada, &*self.testigo)?;
            let bien = matches!(b.verificar_bitacora()?, Estado::Integra(_));
            Ok((b, if bien { "restaurado" } else { "restaurado_alterado" }))
        });
        if let Some((b, aviso)) = self.decir(restaurada) {
            self.archivo.take();
            self.entrar(Ok(b));
            self.avisar(aviso);
        }
    }

    pub fn ver_ajustes(&self) {
        self.con(|d, s| {
            let (p, a) = (s.boveda.perfil()?, s.boveda.ajustes()?);
            let de_fabrica = perfil::Ajustes::default();
            let zona = p.zona();
            let mut zonas = perfil::zonas();
            if !zonas.contains(&p.zona) {
                zonas.insert(0, p.zona.clone());
            }
            d.set_zonas(modelo(zonas.into_iter().map(SharedString::from).collect()));
            d.set_perfil(Perfil {
                nombre: p.nombre.into(),
                cedula: p.cedula.into(),
                consultorio: p.consultorio.into(),
                zona: p.zona.into(),
            });
            d.set_ajustes(Ajustes {
                bloqueo: lugar(&BLOQUEOS, a.bloqueo, de_fabrica.bloqueo),
                carpeta: a.carpeta.unwrap_or_default().into(),
                automatico: a.automatico,
                conservar: lugar(&CONSERVAR, a.conservar, de_fabrica.conservar),
            });
            let ultimo = respaldo::situacion(&s.boveda)?.ultimo;
            d.set_ultimo_respaldo(ultimo.map(|t| hora(t, &zona)).unwrap_or_default().into());
            d.set_puntos(0);
            d.set_pantalla(Pantalla::Ajustes);
            Ok(())
        });
    }

    /// Cambia algo con la sesión abierta, dice que se hizo y vuelve a mostrar los ajustes.
    fn cambiar(&self, aviso: &str, f: impl FnOnce(&Boveda) -> Resultado<()>) -> bool {
        self.datos(|_, d| d.set_aviso("".into()));
        let bien = self.con(|_, s| f(&s.boveda));
        if bien {
            self.ver_ajustes();
            self.avisar(aviso);
        }
        bien
    }

    pub fn guardar_perfil(&self, p: Perfil) {
        self.cambiar("perfil", |b| {
            b.guardar_perfil(&perfil::Perfil {
                nombre: p.nombre.into(),
                cedula: p.cedula.into(),
                consultorio: p.consultorio.into(),
                zona: p.zona.into(),
            })
        });
    }

    pub fn cambiar_clave(&self, actual: &str, nueva: &str, otra: &str) {
        self.cambiar("clave", |b| {
            iguales(nueva, otra)?;
            b.cambiar(Entrada::Clave(actual), Some(nueva), None)
        });
    }

    pub fn guardar_ajustes(&self, a: Ajustes) {
        let de =
            |opciones: &[u32], i: i32, de_fabrica| opciones.get(i as usize).copied().unwrap_or(de_fabrica);
        let de_fabrica = perfil::Ajustes::default();
        self.cambiar("ajustes", |b| {
            b.guardar_ajustes(&perfil::Ajustes {
                bloqueo: de(&BLOQUEOS, a.bloqueo, de_fabrica.bloqueo),
                carpeta: (!a.carpeta.is_empty()).then(|| a.carpeta.into()),
                automatico: a.automatico,
                conservar: de(&CONSERVAR, a.conservar, de_fabrica.conservar),
                plantilla: b.ajustes()?.plantilla,
            })
        });
    }

    pub fn elegir_carpeta(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let ruta = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_title(v.global::<Textos>().get_elige_carpeta())
            .pick_folder();
        self.actividad();
        // La ruta se guarda como texto: una que no lo sea se rechaza en vez de guardarse cambiada.
        match ruta.as_deref().map(Path::to_str) {
            Some(Some(ruta)) => self.con_carpeta(ruta),
            Some(None) => self.datos(|_, d| d.set_error("archivo".into())),
            None => {}
        }
    }

    pub fn con_carpeta(&self, ruta: &str) {
        self.datos(|v, _| {
            let a = v.global::<Datos>().get_ajustes();
            self.guardar_ajustes(Ajustes { carpeta: ruta.into(), ..a });
        });
    }

    pub fn respaldar(&self) {
        let bien = self.cambiar("respaldo", |b| {
            let a = b.ajustes()?;
            let carpeta = a.carpeta.ok_or(Error::SinCarpeta)?;
            respaldo::crear(b, Path::new(&carpeta), a.conservar)?;
            b.atestiguar(&*self.testigo);
            Ok(())
        });
        self.actividad(); // una carpeta lenta no es una suspensión
        if bien {
            self.revisar_respaldo();
        }
    }

    /// Si hay algo que avisar sobre los respaldos.
    pub fn revisar_respaldo(&self) {
        self.con(|d, s| {
            let a = s.boveda.ajustes()?;
            let atendido = a.automatico || a.carpeta.is_none();
            d.set_respaldo_urge(atendido && respaldo::situacion(&s.boveda)?.urge());
            Ok(())
        });
    }

    pub fn ver_bitacora(&self) {
        self.con(|d, s| {
            d.set_bitacora_estado("".into());
            d.set_limite_sucesos(SUCESOS as i32);
            d.set_pantalla(Pantalla::Bitacora);
            s.boveda.registrar(Accion::VerBitacora, "", &[])
        });
        self.filtrar(0, "", "");
    }

    /// Los dos días van incluidos, en la zona del perfil.
    pub fn filtrar(&self, grupo: i32, desde: &str, hasta: &str) {
        self.con(|d, s| {
            let zona = s.boveda.perfil()?.zona();
            let inicio = |texto: &str, dias: i64| -> Resultado<Option<i64>> {
                if texto.trim().is_empty() {
                    return Ok(None);
                }
                let dia = Date::strptime("%d/%m/%Y", texto.trim()).map_err(|_| Error::Dato("fecha"))?;
                let dia = dia.checked_add(dias.days()).map_err(|_| Error::Dato("fecha"))?;
                let momento = dia.to_zoned(zona.clone()).map_err(|_| Error::Dato("fecha"))?;
                Ok(Some(momento.timestamp().as_millisecond()))
            };
            let grupo = GRUPOS.get(grupo as usize).copied().unwrap_or("");
            let filtro = Filtro { grupo, desde: inicio(desde, 0)?, hasta: inicio(hasta, 1)? };
            let sucesos = s.boveda.eventos(&filtro, SUCESOS)?.into_iter().map(|e| Suceso {
                id: e.id as i32,
                cuando: hora(e.momento, &zona).into(),
                accion: e.accion.into(),
                objeto: e.objeto.chars().take(8).collect::<String>().into(),
            });
            d.set_sucesos(modelo(sucesos.collect()));
            Ok(())
        });
    }

    pub fn verificar(&self) {
        self.con(|d, s| {
            s.boveda.atestiguar(&*self.testigo);
            let (estado, numero) = match s.boveda.verificar_bitacora()? {
                Estado::Integra(n) => ("integra", n),
                Estado::Alterada(n) => ("alterada", n),
                Estado::Cortada(n) => ("cortada", n),
                Estado::SinTestigo(n) => ("sin_testigo", n),
            };
            d.set_bitacora_numero(numero as i32);
            d.set_bitacora_estado(estado.into());
            Ok(())
        });
    }

    /// Alguien está usando la app.
    pub fn actividad(&self) {
        self.reloj.set((Instant::now(), SystemTime::now()));
    }

    /// Cada pocos segundos: ¿ya nadie la usa, o la computadora estuvo suspendida?
    pub fn revisar_tiempo(&self, ahora: Instant, pared: SystemTime) {
        let (ultima, vistazo) = self.reloj.get();
        self.reloj.set((ultima, pared));
        // El reloj de la pared sigue corriendo en la suspensión; `Instant`, no en todos los sistemas.
        if pared.duration_since(vistazo).is_ok_and(|hueco| hueco > HUECO) {
            return self.bloquear(Motivo::Suspension);
        }
        // Con la llave de recuperación recién usada todavía no hay sesión, pero la bóveda está abierta.
        let ajustes = self.sesion.borrow().as_ref().and_then(|s| s.boveda.ajustes().ok());
        let minutos = ajustes.unwrap_or_default().bloqueo;
        if minutos > 0 && ahora.duration_since(ultima) >= Duration::from_secs(u64::from(minutos) * 60) {
            self.bloquear(Motivo::Inactividad);
        }
    }

    /// Guarda lo escrito y borra las llaves de la memoria. Si no se pudo guardar, no bloquea: se vería el
    /// error y se perdería el texto; se intenta otra vez en el siguiente vistazo.
    pub fn bloquear(&self, motivo: Motivo) {
        if self.sesion.borrow().is_none() {
            // Un trámite sin sesión también tiene llaves en la memoria.
            if self.tramite.borrow().is_some() || self.recuperada.borrow().is_some() {
                self.ir_a_acceso();
            }
            return;
        }
        // Un valor a medio escribir no puede dejar la sesión abierta: se pierde, y se dice.
        let sin_guardar = {
            let sesion = self.sesion.borrow();
            sesion.as_ref().and_then(|s| s.nota.as_ref()).is_some_and(crate::notas::Abierta::a_medias)
        };
        if !self.guardar_escrito() {
            return;
        }
        self.con(|_, s| {
            // Que no se pueda anotar o respaldar no debe dejar la sesión abierta.
            let _ = s.boveda.registrar(Accion::Bloquear, "", &[]);
            if !matches!(motivo, Motivo::Suspension) {
                let _ = respaldo::automatico(&s.boveda, false);
            }
            s.boveda.atestiguar(&*self.testigo);
            Ok(())
        });
        let mut perdido = if sin_guardar { "campo_perdido" } else { "" };
        self.datos(|_, d| {
            if crate::expedientes::ficha_a_medias(d) {
                perdido = "ficha_perdida";
            } else if crate::plantillas::plantilla_a_medias(d) {
                perdido = "plantilla_perdida";
            } else if crate::adjuntos::tarea_a_medias(d) {
                perdido = "tarea_perdida";
            } else if crate::citas::agenda_a_medias(d) {
                let gasto = d.get_pantalla() == Pantalla::Finanzas;
                perdido = if gasto { "gasto_perdido" } else { "agenda_perdida" };
            }
        });
        *self.sesion.borrow_mut() = None; // borra las llaves de la memoria y suelta el candado
        self.vaciar();
        self.ir_a_acceso();
        self.avisar(match motivo {
            _ if !perdido.is_empty() => perdido,
            Motivo::Persona => "",
            Motivo::Inactividad => "inactividad",
            Motivo::Suspension => "suspension",
        });
    }

    /// Después de cerrar la ventana. Un respaldo que falla no estorba: queda anotado y se avisa al volver.
    pub fn despedirse(&self) {
        if let Some(s) = self.sesion.take() {
            let _ = respaldo::automatico(&s.boveda, true);
            s.boveda.atestiguar(&*self.testigo);
        }
    }

    fn vaciar(&self) {
        self.datos(|_, d| {
            d.set_perfil(Perfil::default());
            d.set_ajustes(Ajustes::default());
            d.set_sucesos(ModelRc::default());
            d.set_ultimo_respaldo("".into());
            d.set_respaldo_urge(false);
        });
        self.vaciar_expedientes();
    }
}

fn iguales(una: &str, otra: &str) -> Resultado<()> {
    if una == otra { Ok(()) } else { Err(Error::NoCoincide) }
}

/// Escribe y espera a que llegue al disco: la USB se puede quitar enseguida.
fn guardar_en(ruta: &Path, datos: &[u8]) -> Resultado<()> {
    use std::io::Write;
    let mut archivo = std::fs::File::create(ruta)?;
    archivo.write_all(datos)?;
    Ok(archivo.sync_all()?)
}

fn datos_kit(t: &Textos, kit: &[u8; 32]) -> serde_json::Value {
    let texto = recuperacion::texto(kit);
    let s = |v: SharedString| v.to_string();
    serde_json::json!({
        "idioma": "es",
        "titulo": s(t.get_kit_titulo()),
        "generado": jiff::Zoned::now().strftime("%d/%m/%Y %H:%M").to_string(),
        "organizacion": "Monali Lite",
        "profesionista": { "nombre": "", "cedula": "" },
        "textos": {
            "leyenda": s(t.get_pdf_leyenda()), "pagina": s(t.get_pdf_pagina()), "de": s(t.get_pdf_de()),
            "hash": "", "cedula": "", "anexos": "",
        },
        "para_que": s(t.get_kit_para_que()),
        "como": s(t.get_kit_como()),
        "sin": s(t.get_kit_sin()),
        "grupos": texto.split('-').collect::<Vec<_>>(),
    })
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &std::rc::Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = std::rc::Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_medir, |app, clave, nombre| app.medir(&clave, &nombre));
    al!(on_alta, |app, nombre, clave, otra| app.alta(&nombre, &clave, &otra));
    al!(on_guardar_kit, |app| app.guardar_kit());
    al!(on_confirmar_kit, |app, tecleado| app.confirmar_kit(&tecleado));
    al!(on_cancelar, |app| app.cancelar());
    al!(on_abrir, |app, clave| app.abrir(&clave));
    al!(on_abrir_con_kit, |app, texto| app.abrir_con_kit(&texto));
    al!(on_clave_nueva, |app, clave, otra| app.clave_nueva(&clave, &otra));
    al!(on_elegir_respaldo, |app| app.elegir_respaldo());
    al!(on_restaurar, |app, escrito| app.restaurar(&escrito));
    al!(on_guardar_perfil, |app, perfil| app.guardar_perfil(perfil));
    al!(on_cambiar_clave, |app, actual, nueva, otra| app.cambiar_clave(&actual, &nueva, &otra));
    al!(on_cambiar_kit, |app, actual| app.cambiar_kit(&actual));
    al!(on_guardar_ajustes, |app, ajustes| app.guardar_ajustes(ajustes));
    al!(on_elegir_carpeta, |app| app.elegir_carpeta());
    al!(on_respaldar, |app| app.respaldar());
    al!(on_filtrar, |app, grupo, desde, hasta| app.filtrar(grupo, &desde, &hasta));
    al!(on_verificar, |app| app.verificar());
    al!(on_actividad, |app| app.actividad());
    al!(on_revisar_tiempo, |app| app.revisar_tiempo(Instant::now(), SystemTime::now()));
    al!(on_bloquear, |app| app.bloquear(Motivo::Persona));
    al!(on_suspender, |app| app.bloquear(Motivo::Suspension));
}
