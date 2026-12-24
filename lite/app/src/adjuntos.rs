//! Los adjuntos y las tareas del expediente abierto.

use std::path::Path;
use std::rc::Rc;

use jiff::civil::Date;
use monali_nucleo::adjuntos::{Abierto, Adjunto, Destino};
use monali_nucleo::tareas::{Estado, Tarea};
use monali_nucleo::{Error, Resultado, agenda};
use slint::{ComponentHandle, Model};

use crate::cuenta::hora;
use crate::{Acciones, App, Confirmar, Datos, Fila, Pestana, Sesion, Textos, VistaNotas, modelo};

fn medida(bytes: i64) -> String {
    match bytes as f64 / 1024.0 {
        kb if kb < 1024.0 => format!("{} KB", kb.ceil()),
        kb => format!("{:.1} MB", kb / 1024.0),
    }
}

/// El renglón con ese uid; el vacío, si no está.
fn elegida(filas: &slint::ModelRc<Fila>, uid: &str) -> Fila {
    filas.iter().find(|f| f.uid == uid).unwrap_or_default()
}

/// Hay una tarea escrita que no se ha agregado.
pub fn tarea_a_medias(datos: &Datos) -> bool {
    !datos.get_tarea_nueva().trim().is_empty()
}

impl Sesion {
    /// Los del expediente, o los de la nota abierta: los suyos, o los del anexo que se está escribiendo.
    fn mostrar_adjuntos(&mut self, t: &Textos<'_>, datos: &Datos<'_>) -> Resultado<()> {
        let Some(e) = &self.expediente else { return Ok(()) };
        let mut adjuntos = self.boveda.adjuntos(&e.uid)?;
        let de_nota = datos.get_pestana() == Pestana::Notas;
        if let (true, Some(n)) = (de_nota, &mut self.nota) {
            adjuntos.retain(|a| a.nota == n.uid && n.uid.is_some());
            n.adjuntos = adjuntos.len() as i32;
            datos.set_adjuntos_nota(n.adjuntos);
        } else if let (true, Some((n, _))) = (de_nota, &self.leida) {
            let anexando = datos.get_anexando();
            let por_anexar =
                |a: &Adjunto| a.anexo.as_ref().is_some_and(|uid| n.anexos.iter().all(|x| x.uid != *uid));
            adjuntos.retain(|a| a.nota.as_ref() == Some(&n.uid) && por_anexar(a) == anexando);
            if anexando {
                datos.set_adjuntos_anexo(adjuntos.len() as i32);
            }
        }
        let puede = !de_nota || self.nota.is_some() || datos.get_anexando();
        let zona = self.boveda.perfil()?.zona();
        let filas = adjuntos.into_iter().map(|a| {
            let lugar = if a.anexo.is_some() { 2 } else { a.nota.is_some().into() };
            // En la pestaña solo se archivan los que no son de una nota; los de una nota se quitan desde ella.
            let quitar = puede && a.archivado.is_none() && (de_nota || lugar == 0);
            Fila {
                uid: a.uid.into(),
                nombre: a.nombre.map_or_else(|| t.get_no_abre(), Into::into),
                detalle: format!("{} · {}", hora(a.fecha, &zona), medida(a.tamano)).into(),
                numero: lugar + 4 * i32::from(a.archivado.is_some()) + 8 * i32::from(quitar),
                alerta: false,
            }
        });
        datos.set_adjuntos(modelo(filas.collect()));
        datos.set_puede_adjuntar(puede);
        datos.set_adjunto(Fila::default());
        datos.set_confirmar(Confirmar::Nada);
        Ok(())
    }

    fn mostrar_tareas(&mut self, t: &Textos<'_>, datos: &Datos<'_>) -> Resultado<()> {
        let Some(e) = &self.expediente else { return Ok(()) };
        self.tareas = self.boveda.tareas(&e.uid)?;
        let hoy = agenda::hoy(&self.boveda.perfil()?.zona());
        let filas = self.tareas.iter().map(|tarea| Fila {
            uid: (&tarea.uid).into(),
            nombre: tarea.descripcion.as_deref().map_or_else(|| t.get_no_abre(), Into::into),
            detalle: tarea
                .fecha_limite
                .map(|f| f.strftime("%d/%m/%Y").to_string())
                .unwrap_or_default()
                .into(),
            numero: tarea.estado as i32 + if tarea.descripcion.is_some() { 0 } else { 4 },
            alerta: tarea.vencida(hoy),
        });
        datos.set_tareas(modelo(filas.collect()));
        datos.set_tarea(Fila::default());
        Ok(())
    }

    /// Quita de la ventana los adjuntos que se estaban viendo.
    pub fn cerrar_adjuntos(datos: &Datos<'_>) {
        datos.set_adjuntos(modelo(vec![]));
        datos.set_adjunto(Fila::default());
        datos.set_adjuntos_nota(0);
        datos.set_adjuntos_anexo(0);
    }
}

impl App {
    /// Los de la pestaña, o los de la nota abierta.
    pub fn ver_adjuntos(&self) {
        if !self.guardar() {
            return;
        }
        self.con_textos(|t, datos, s| {
            s.mostrar_adjuntos(t, datos)?;
            datos.set_aviso("".into());
            if datos.get_pestana() == Pestana::Notas {
                datos.set_vista_notas(VistaNotas::Adjuntos);
            }
            Ok(())
        });
    }

    /// De vuelta a la nota.
    fn cerrar_adjuntos(&self) {
        self.con(|datos, s| {
            datos.set_aviso("".into());
            datos.set_vista_notas(if s.nota.is_some() { VistaNotas::Escribir } else { VistaNotas::Leer });
            Ok(())
        });
    }

    fn elegir_adjunto(&self, uid: &str) {
        self.con(|datos, _| {
            datos.set_adjunto(elegida(&datos.get_adjuntos(), uid));
            datos.set_aviso("".into());
            Ok(())
        });
    }

    fn elegir_archivo(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let ruta = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_title(v.global::<Textos>().get_elige_adjunto())
            .add_filter("PDF, JPEG, PNG", &["pdf", "jpg", "jpeg", "png", "PDF", "JPG", "JPEG", "PNG"])
            .pick_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.adjuntar(&ruta);
        }
    }

    pub fn adjuntar(&self, ruta: &Path) {
        let bien = self.con_textos(|t, datos, s| {
            datos.set_aviso("".into());
            let Some(e) = &s.expediente else { return Ok(()) };
            if datos.get_pestana() == Pestana::Adjuntos {
                s.boveda.adjuntar(Destino::Expediente(&e.uid), ruta)?;
            } else if let Some(n) = &mut s.nota {
                // Una nota nueva se guarda para tener de qué colgarlo; si el archivo no se admite, no.
                n.uid = Some(s.boveda.juntos(|| {
                    let uid = match &n.uid {
                        Some(uid) => uid.clone(),
                        None => s.boveda.guardar_nota(&n.borrador(&e.uid))?,
                    };
                    s.boveda.adjuntar(Destino::Nota(&uid), ruta)?;
                    Ok(uid)
                })?);
            } else if let Some((n, _)) = &s.leida {
                s.boveda.adjuntar(Destino::Anexo(&n.uid), ruta)?;
            }
            s.mostrar_adjuntos(t, datos)
        });
        self.actividad();
        if bien {
            self.avisar("adjunto");
        }
    }

    fn guardar_copia(&self) {
        let (Some(v), Some(abierto)) = (self.ventana.upgrade(), self.abrir_adjunto()) else { return };
        let ruta = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_title(v.global::<Textos>().get_elige_copia())
            .set_file_name(&abierto.nombre)
            .save_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.copiar(&abierto, &ruta);
        }
    }

    /// El que está a la vista, si su firma verifica.
    pub fn abrir_adjunto(&self) -> Option<Abierto> {
        let mut abierto = None;
        self.con(|datos, s| {
            datos.set_aviso("".into());
            abierto = Some(s.boveda.abrir_adjunto(&datos.get_adjunto().uid)?);
            Ok(())
        });
        abierto
    }

    pub fn copiar(&self, abierto: &Abierto, ruta: &Path) {
        let bien = self.con(|_, s| s.boveda.descargar(abierto, ruta));
        self.actividad();
        if bien {
            self.avisar("copia");
        }
    }

    fn quitar_adjunto(&self) {
        let mut aviso = "adjunto_quitado";
        let bien = self.con_textos(|t, datos, s| {
            s.boveda.quitar_adjunto(&datos.get_adjunto().uid)?;
            if datos.get_pestana() == Pestana::Adjuntos {
                aviso = "adjunto_archivado";
            }
            s.mostrar_adjuntos(t, datos)
        });
        if bien {
            self.avisar(aviso);
        }
    }

    pub fn ver_tareas(&self) {
        self.con_textos(|t, datos, s| s.mostrar_tareas(t, datos));
    }

    fn elegir_tarea(&self, uid: &str) {
        self.con(|datos, _| {
            datos.set_tarea(elegida(&datos.get_tareas(), uid));
            datos.set_aviso("".into());
            Ok(())
        });
    }

    fn agregar_tarea(&self) {
        let bien = self.con_textos(|t, datos, s| {
            datos.set_aviso("".into());
            let Some(e) = &s.expediente else { return Ok(()) };
            let fecha = datos.get_tarea_fecha();
            let fecha_limite = match fecha.trim() {
                "" => None,
                fecha => Some(Date::strptime("%d/%m/%Y", fecha).map_err(|_| Error::Dato("fecha"))?),
            };
            let descripcion = Some(datos.get_tarea_nueva().into());
            let expediente = e.uid.clone();
            s.boveda.guardar_tarea(&Tarea { expediente, descripcion, fecha_limite, ..Tarea::default() })?;
            datos.set_tarea_nueva("".into());
            datos.set_tarea_fecha("".into());
            s.mostrar_tareas(t, datos)
        });
        if bien {
            self.avisar("tarea");
        }
    }

    fn cambiar_tarea(&self, estado: usize) {
        let bien = self.con_textos(|t, datos, s| {
            let uid = datos.get_tarea().uid;
            let tarea = s.tareas.iter().find(|t| uid == t.uid.as_str()).ok_or(Error::NoEsta)?;
            let estado = Estado::TODOS.get(estado).copied().unwrap_or_default();
            s.boveda.guardar_tarea(&Tarea { estado, ..tarea.clone() })?;
            s.mostrar_tareas(t, datos)
        });
        if bien {
            self.avisar("tarea");
        }
    }
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_ver_adjuntos, |app| app.ver_adjuntos());
    al!(on_cerrar_adjuntos, |app| app.cerrar_adjuntos());
    al!(on_elegir_adjunto, |app, uid| app.elegir_adjunto(&uid));
    al!(on_elegir_archivo, |app| app.elegir_archivo());
    al!(on_guardar_copia, |app| app.guardar_copia());
    al!(on_quitar_adjunto, |app| app.quitar_adjunto());
    al!(on_elegir_tarea, |app, uid| app.elegir_tarea(&uid));
    al!(on_agregar_tarea, |app| app.agregar_tarea());
    al!(on_cambiar_tarea, |app, estado| app.cambiar_tarea(estado.max(0) as usize));
}
