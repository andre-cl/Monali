//! Ventana de Monali Lite. Aquí solo se conecta la interfaz con `monali-nucleo`.
#![cfg_attr(windows, windows_subsystem = "windows")]

mod cuenta;
mod lienzo;
mod llavero;
#[cfg(test)]
mod pruebas;
mod suspension;

use std::cell::{Cell, RefCell};
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Instant, SystemTime};

use jiff::{ToSpan, civil::Date};
use lienzo::Lienzo;
use monali_nucleo::base::{self, Boveda, Paciente, simple};
use monali_nucleo::bitacora::Accion;
use monali_nucleo::editor::{CURSIVA, Editor, NEGRITA, SALTO, Tipo};
use monali_nucleo::perfil::Perfil as MiPerfil;
use monali_nucleo::testigo::Testigo;
use monali_nucleo::{Error, Resultado, agenda, ejemplo, markdown, pdf};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use zeroize::Zeroizing;

slint::include_modules!();

struct Sesion {
    boveda: Boveda,
    pacientes: Vec<Paciente>,
    actual: Option<Paciente>,
    pendiente: bool,
    /// `None`: la nota trae algo que el editor no sabe mostrar y se edita como Markdown.
    editor: Option<Editor>,
    lunes: Date,
}

impl Sesion {
    fn nota(&self, datos: &Datos) -> String {
        match &self.editor {
            Some(e) => e.doc().a_markdown(),
            None => datos.get_nota().into(),
        }
    }
}

struct App {
    ventana: slint::Weak<Ventana>,
    dir: PathBuf,
    /// Dónde se apunta, fuera de `dir`, el último evento de la bitácora.
    testigo: Box<dyn Testigo>,
    sesion: RefCell<Option<Sesion>>,
    lienzo: RefCell<Lienzo>,
    /// Último clic en el editor: cuándo, dónde y cuántos seguidos.
    clics: RefCell<(Instant, f32, f32, i32)>,
    tramite: RefCell<Option<cuenta::Tramite>>,
    /// Abierta con la llave de recuperación: falta elegir la contraseña nueva.
    recuperada: RefCell<Option<(Boveda, Zeroizing<[u8; 32]>)>>,
    /// El respaldo que se va a restaurar.
    archivo: RefCell<Option<PathBuf>>,
    /// La última vez que alguien la usó, y el último vistazo al reloj de la pared.
    reloj: Cell<(Instant, SystemTime)>,
}

fn modelo<T: Clone + 'static>(v: Vec<T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from(v))
}

fn fila(p: &Paciente) -> Fila {
    Fila { uid: (&p.uid).into(), nombre: p.nombre().into(), telefono: (&p.telefono).into() }
}

impl App {
    /// Corre `f` con la sesión abierta y muestra el error, si lo hay. Sin sesión no hace nada.
    fn con(&self, f: impl FnOnce(&Datos, &mut Sesion) -> Resultado<()>) -> bool {
        let Some(v) = self.ventana.upgrade() else { return false };
        let datos = v.global::<Datos>();
        let mut sesion = self.sesion.borrow_mut();
        let Some(s) = sesion.as_mut() else { return false };
        let resultado = f(&datos, s);
        datos.set_error(resultado.as_ref().err().map_or("", Error::codigo).into());
        resultado.is_ok()
    }

    fn entrar(&self, resultado: Resultado<Boveda>) {
        self.actividad(); // abrir o restaurar algo grande no es una suspensión
        let Some(v) = self.ventana.upgrade() else { return };
        let datos = v.global::<Datos>();
        let abierta = resultado.and_then(|boveda| {
            let pacientes = boveda.pacientes()?;
            let zona = boveda.perfil()?.zona();
            boveda.atestiguar(&*self.testigo);
            Ok(Sesion {
                boveda,
                pacientes,
                actual: None,
                pendiente: false,
                editor: None,
                lunes: agenda::lunes(agenda::hoy(&zona)),
            })
        });
        match abierta {
            Ok(s) => {
                *self.sesion.borrow_mut() = Some(s);
                datos.set_aviso("".into());
                self.listar("");
                self.revisar_respaldo();
                datos.set_pantalla(Pantalla::Pacientes);
            }
            Err(e) => {
                datos.set_aviso("".into());
                datos.set_error(e.codigo().into());
            }
        }
    }

    fn listar(&self, buscado: &str) {
        self.con(|datos, s| {
            let buscado = simple(buscado.trim());
            let filas = s.pacientes.iter().filter(|p| simple(&p.nombre()).contains(&buscado));
            datos.set_pacientes(modelo(filas.map(fila).collect()));
            datos.set_total(s.pacientes.len() as i32);
            Ok(())
        });
    }

    /// Guarda lo escrito, si falta. `false` si no se pudo: quien llama no debe cambiar de pantalla.
    fn guardar(&self) -> bool {
        self.con(|datos, s| {
            if let (true, Some(p)) = (s.pendiente, &s.actual) {
                s.boveda.guardar_nota(&p.uid, &s.nota(datos))?;
                s.pendiente = false;
                datos.set_guardado(true);
            }
            Ok(())
        })
    }

    /// Corre `f` en el editor y vuelve a dibujar. `true` en el resultado de `f` = el documento cambió.
    fn editar(&self, f: impl FnOnce(&mut Editor, &mut Lienzo) -> bool) {
        self.con(|datos, s| {
            let Some(e) = &mut s.editor else { return Ok(()) };
            let mut lienzo = self.lienzo.borrow_mut();
            if f(e, &mut lienzo) {
                s.pendiente = true;
                datos.set_guardado(false);
            }
            dibujar(datos, e, &mut lienzo);
            Ok(())
        });
    }

    /// Las teclas que dependen de cómo se ve el texto. `false`: que la atienda el campo de Slint.
    fn tecla(&self, tecla: &str, mayus: bool, ctrl: bool) -> bool {
        use slint::platform::Key;
        let es = |k: Key| tecla == SharedString::from(k).as_str();
        let vertical = if es(Key::UpArrow) {
            -1.0
        } else if es(Key::DownArrow) {
            1.0
        } else if es(Key::PageUp) {
            -400.0
        } else if es(Key::PageDown) {
            400.0
        } else {
            0.0
        };
        let orilla = es(Key::Home) || es(Key::End);
        if !ctrl && (vertical != 0.0 || orilla) {
            self.editar(|e, l| {
                let i = e.cursor();
                let j = if orilla { l.orilla(i, es(Key::End)) } else { l.vertical(i, vertical) };
                e.mover(if mayus { e.ancla() } else { j }, j);
                false
            });
            return true;
        }
        if mayus && !ctrl && es(Key::Return) {
            self.editar(|e, _| {
                let (a, b) = e.seleccion();
                let mut texto = e.doc().texto().to_owned();
                texto.replace_range(a..b, &SALTO.to_string());
                e.cambio(&texto, a + SALTO.len_utf8());
                true
            });
            return true;
        }
        if !ctrl && es(Key::Backspace) {
            let mut quitado = false;
            self.editar(|e, _| {
                quitado = e.retroceso();
                quitado
            });
            return quitado;
        }
        let comando = match tecla.to_lowercase().as_str() {
            "b" => "negritas",
            "i" => "cursiva",
            "z" if mayus => "rehacer",
            "z" => "deshacer",
            "y" => "rehacer",
            _ => return false,
        };
        if ctrl {
            self.formato(comando);
        }
        ctrl
    }

    fn formato(&self, comando: &str) {
        self.editar(|e, _| {
            let antes = e.doc().clone();
            match comando {
                "negritas" => e.alternar(NEGRITA),
                "cursiva" => e.alternar(CURSIVA),
                "titulo" => e.alternar_tipo(Tipo::Titulo(2)),
                "lista" => e.alternar_tipo(Tipo::Vineta),
                "numerada" => e.alternar_tipo(Tipo::Numero),
                "deshacer" => e.deshacer(),
                _ => e.rehacer(),
            }
            antes != *e.doc()
        });
    }

    /// Un clic (`nuevo`) o el arrastre que le sigue. Dos clics toman la palabra; tres, el párrafo.
    fn punto(&self, x: f32, y: f32, nuevo: bool, extender: bool) {
        let mut clics = self.clics.borrow_mut();
        if nuevo {
            let seguido = clics.0.elapsed().as_millis() < 400 && (x - clics.1).hypot(y - clics.2) < 5.0;
            *clics = (Instant::now(), x, y, if seguido { clics.3 % 3 + 1 } else { 1 });
        } else if clics.3 != 1 {
            return;
        }
        self.editar(|e, l| {
            let i = l.en(x, y);
            let (a, b) = match clics.3 {
                1 => (if extender || !nuevo { e.ancla() } else { i }, i),
                2 => l.palabra(x, y),
                _ => l.parrafo(i),
            };
            e.mover(a, b);
            false
        });
    }

    fn ver_paciente(&self, uid: &str) {
        if !self.guardar() {
            return;
        }
        let bien = self.con(|datos, s| {
            let Some(p) = s.pacientes.iter().find(|p| p.uid == uid).cloned() else { return Ok(()) };
            let nota = s.boveda.nota(uid)?;
            s.editor = Editor::de_markdown(&nota);
            datos.set_con_formato(s.editor.is_some());
            datos.set_nota(nota.into());
            datos.set_paciente(fila(&p));
            datos.set_guardado(true);
            s.actual = Some(p);
            Ok(())
        });
        if bien {
            self.editar(|_, _| false);
            self.con(|datos, _| {
                datos.set_pantalla(Pantalla::Nota);
                Ok(())
            });
        }
    }

    fn ver_semana(&self, cambio: i32) {
        self.con(|datos, s| {
            let zona = s.boveda.perfil()?.zona();
            s.lunes = if cambio == 0 {
                agenda::lunes(agenda::hoy(&zona))
            } else {
                s.lunes + (7 * i64::from(cambio)).days()
            };
            let limite = |dias: i64| agenda::instante(s.lunes + dias.days(), 0, 0, &zona);
            let citas = s.boveda.citas(limite(0), limite(7))?.into_iter().map(|c| {
                let (dia, minuto) = agenda::lugar(c.inicio, &zona);
                let paciente = s.pacientes.iter().find(|p| p.uid == c.paciente);
                Bloque {
                    dia,
                    minuto,
                    duracion: ((c.fin - c.inicio) / 60) as i32,
                    hora: format!("{}:{:02}", minuto / 60, minuto % 60).into(),
                    nombre: paciente.map(Paciente::nombre).unwrap_or_default().into(),
                    uid: c.paciente.into(),
                }
            });
            datos.set_citas(modelo(citas.collect()));
            let dias = (0..7i64).map(|i| (s.lunes + i.days()).strftime("%d/%m").to_string().into());
            datos.set_dias(modelo(dias.collect::<Vec<SharedString>>()));
            Ok(())
        });
    }

    /// Quita de la ventana todo lo de los pacientes.
    fn vaciar_expedientes(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let datos = v.global::<Datos>();
        datos.set_pacientes(ModelRc::default());
        datos.set_total(0);
        datos.set_citas(ModelRc::default());
        datos.set_tramos(ModelRc::default());
        datos.set_seleccion(ModelRc::default());
        datos.set_escrito("".into());
        *self.lienzo.borrow_mut() = Lienzo::nuevo();
        datos.set_paciente(Fila::default());
        datos.set_nota("".into());
    }

    fn crear_pdf(&self) {
        self.guardar();
        let Some(v) = self.ventana.upgrade() else { return };
        let t = v.global::<Textos>();
        let mut bytes = vec![];
        let bien = self.con(|datos, s| {
            let Some(p) = &s.actual else { return Ok(()) };
            let yo = s.boveda.perfil()?;
            bytes = pdf::crear(pdf::Plantilla::Nota, &datos_pdf(&t, &yo, p, &s.nota(datos)))?;
            Ok(())
        });
        if !bien || bytes.is_empty() {
            return;
        }
        // Sin la sesión tomada: el diálogo deja correr los demás eventos de la ventana.
        let dialogo = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_file_name(t.get_pdf_archivo())
            .add_filter("PDF", &["pdf"]);
        let ruta = dialogo.save_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.con(|_, s| {
                std::fs::write(ruta, bytes)?;
                let paciente = s.actual.as_ref().map_or("", |p| &p.uid);
                s.boveda.registrar(Accion::ExpedientePdf, paciente, &[])
            });
        }
    }
}

/// Los datos que esperan las plantillas de Monali (`frontend/src/pdf/datos.ts`).
fn datos_pdf(t: &Textos, yo: &MiPerfil, p: &Paciente, nota: &str) -> serde_json::Value {
    let s = |v: SharedString| v.to_string();
    let hoy = agenda::hoy(&yo.zona()).strftime("%d/%m/%Y").to_string();
    serde_json::json!({
        "tipo": "nota",
        "idioma": "es",
        "titulo": s(t.get_pdf_titulo()),
        "generado": hoy,
        "organizacion": yo.consultorio,
        "profesionista": { "nombre": yo.nombre, "cedula": yo.cedula },
        "textos": {
            "leyenda": s(t.get_pdf_leyenda()), "pagina": s(t.get_pdf_pagina()), "de": s(t.get_pdf_de()),
            "hash": "", "cedula": s(t.get_pdf_cedula()), "anexos": "",
        },
        "pacientes": [{ "nombre": p.nombre(), "filas": [[s(t.get_pdf_telefono()), p.telefono]] }],
        "secciones": [],
        "notas": [{
            "titulo": s(t.get_pdf_nota()),
            "meta": [s(t.get_pdf_aviso())],
            "sha256": null,
            "campos": [{ "etiqueta": s(t.get_pdf_nota()), "arbol": markdown::arbol(nota) }],
            "anexos": [],
        }],
        "indice": [],
    })
}

fn dibujar(datos: &Datos, e: &Editor, l: &mut Lienzo) {
    l.acomodar(e.doc(), datos.get_ancho());
    let caja = |r: lienzo::Rect| Caja { x: r.x, y: r.y, ancho: r.ancho, alto: r.alto };
    // Solo lo visible, con un margen para que el desplazamiento no deje huecos.
    let (desde, hasta) = (datos.get_arriba() - 600.0, datos.get_arriba() + datos.get_visible() + 600.0);
    let tramos = l.tramos(desde, hasta).into_iter().map(|t| Tramo {
        sitio: caja(t.sitio),
        texto: t.texto.into(),
        tamano: t.tamano,
        negrita: t.marcas & NEGRITA != 0,
        cursiva: t.marcas & CURSIVA != 0,
        titulo: t.titulo,
    });
    datos.set_tramos(modelo(tramos.collect()));
    let (a, b) = e.seleccion();
    datos.set_seleccion(modelo(l.seleccion(a, b).into_iter().map(caja).collect()));
    datos.set_cursor(caja(l.cursor(e.cursor())));
    datos.set_alto(l.alto());
    datos.set_escrito(e.doc().texto().into());
    datos.set_ancla(e.ancla() as i32);
    datos.set_foco(e.cursor() as i32);
    datos.set_negritas(e.marcas() & NEGRITA != 0);
    datos.set_cursiva(e.marcas() & CURSIVA != 0);
    datos.set_titulo(matches!(e.tipo(), Some(Tipo::Titulo(_))));
    datos.set_lista(e.tipo() == Some(Tipo::Vineta));
    datos.set_numerada(e.tipo() == Some(Tipo::Numero));
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let dir = base::carpeta().ok_or("no se encontró la carpeta de datos")?;
    let (ventana, app) = montar(dir, Box::new(llavero::Llavero::nuevo()))?;
    suspension::vigilar(ventana.as_weak());
    ventana.run()?;
    app.despedirse(); // con la ventana ya cerrada: un disco lento no la deja trabada
    Ok(())
}

/// La ventana con todas sus acciones conectadas.
fn montar(dir: PathBuf, testigo: Box<dyn Testigo>) -> Result<(Ventana, Rc<App>), slint::PlatformError> {
    let ventana = Ventana::new()?;
    let app = Rc::new(App {
        ventana: ventana.as_weak(),
        dir,
        testigo,
        sesion: RefCell::default(),
        lienzo: Lienzo::nuevo().into(),
        clics: (Instant::now(), 0.0, 0.0, 0).into(),
        tramite: RefCell::default(),
        recuperada: RefCell::default(),
        archivo: RefCell::default(),
        reloj: (Instant::now(), SystemTime::now()).into(),
    });
    app.empezar();
    let acciones = ventana.global::<Acciones>();

    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(&app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    cuenta::conectar(&acciones, &app);
    al!(on_ejemplo, |app| {
        app.con(|_, s| {
            ejemplo::cargar(&s.boveda)?;
            s.pacientes = s.boveda.pacientes()?;
            Ok(())
        });
        app.listar("");
    });
    al!(on_buscar, |app, texto| app.listar(&texto));
    al!(on_paciente, |app, uid| app.ver_paciente(&uid));
    al!(on_ir, |app, pantalla| {
        if !app.guardar() {
            return;
        }
        app.con(|datos, _| {
            datos.set_aviso("".into());
            Ok(())
        });
        match pantalla {
            Pantalla::Agenda => app.ver_semana(0),
            Pantalla::Ajustes => return app.ver_ajustes(),
            Pantalla::Bitacora => return app.ver_bitacora(),
            _ => {
                app.listar("");
                app.revisar_respaldo();
            }
        }
        app.con(|datos, _| {
            datos.set_pantalla(pantalla);
            Ok(())
        });
    });
    al!(on_semana, |app, cambio| app.ver_semana(cambio));
    al!(on_editado, |app| {
        app.con(|datos, s| {
            s.pendiente = true;
            datos.set_guardado(false);
            Ok(())
        });
    });
    al!(on_reposo, |app| {
        let falta = app.sesion.borrow().as_ref().is_some_and(|s| s.pendiente);
        if falta {
            app.guardar();
        }
    });
    al!(on_pdf, |app| app.crear_pdf());
    al!(on_escrito, |app, texto, cursor| {
        app.editar(|e, _| {
            let antes = e.doc().clone();
            e.cambio(&texto, cursor.max(0) as usize);
            antes != *e.doc()
        });
    });
    al!(on_movido, |app, texto, ancla, cursor| {
        let (ancla, cursor) = (ancla.max(0) as usize, cursor.max(0) as usize);
        // A media edición el campo avisa del cursor antes que del texto: eso llega por `escrito`.
        let toca = app
            .sesion
            .borrow()
            .as_ref()
            .and_then(|s| s.editor.as_ref())
            .is_some_and(|e| (e.ancla(), e.cursor()) != (ancla, cursor) && texto == e.doc().texto());
        if toca {
            app.editar(|e, _| {
                e.mover(ancla, cursor);
                false
            });
        }
    });
    al!(on_tecla, |app, tecla, mayus, ctrl| app.tecla(&tecla, mayus, ctrl));
    al!(on_formato, |app, comando| app.formato(&comando));
    al!(on_punto, |app, x, y, nuevo, extender| app.punto(x, y, nuevo, extender));
    al!(on_redibujar, |app| app.editar(|_, _| false));
    acciones.on_idioma(|idioma| {
        // Solo falla si falta el idioma en `traducciones/`: se queda el que estaba.
        let _ = slint::select_bundled_translation(&idioma);
    });
    let al_cerrar = Rc::clone(&app);
    ventana.window().on_close_requested(move || {
        // Si lo escrito no se pudo guardar, la ventana sigue abierta con el aviso.
        if al_cerrar.sesion.borrow().is_none() || al_cerrar.guardar() {
            slint::CloseRequestResponse::HideWindow
        } else {
            slint::CloseRequestResponse::KeepWindowShown
        }
    });
    Ok((ventana, app))
}

#[cfg(test)]
mod tests {
    use slint::Model;

    use super::pruebas::{CLAVE, Mentira, clic};
    use super::*;

    #[test]
    fn de_crear_la_cuenta_al_pdf() {
        i_slint_backend_testing::init_no_event_loop();
        let dir = std::env::temp_dir().join(format!("monali-lite-{}", std::process::id()));
        let (v, app) = montar(dir.clone(), Box::new(Mentira::default())).unwrap();
        slint::select_bundled_translation("").unwrap(); // español, sin importar el idioma del equipo
        let (datos, acciones) = (v.global::<Datos>(), v.global::<Acciones>());

        acciones.invoke_alta("Ada Inventada".into(), CLAVE.into(), "otra contraseña".into());
        assert_eq!((datos.get_error().as_str(), base::existe(&dir)), ("no_coincide", false));
        acciones.invoke_alta("Ada Inventada".into(), CLAVE.into(), CLAVE.into());
        let kit = std::env::temp_dir().join(format!("monali-lite-kit-{}.pdf", std::process::id()));
        app.guardar_kit_en(&kit);
        std::fs::remove_file(kit).unwrap();
        let grupos = app.kit_en_tramite().unwrap();
        let grupo = grupos.split('-').nth(datos.get_kit_grupo() as usize - 1).unwrap();
        acciones.invoke_confirmar_kit(grupo.into());
        assert_eq!((datos.get_error().as_str(), datos.get_pantalla()), ("", Pantalla::Pacientes));

        acciones.invoke_ejemplo();
        acciones.invoke_buscar("zoe inventado".into());
        let encontrado = datos.get_pacientes().row_data(0).unwrap();
        acciones.invoke_paciente(encontrado.uid.clone());
        assert_eq!(datos.get_pantalla(), Pantalla::Nota);
        assert!(datos.get_con_formato() && datos.get_tramos().row_count() > 3);

        // Todo lo escrito se reemplaza, y las negritas se ponen con el botón y con el teclado.
        acciones.invoke_escrito("Acción y pingüino".into(), 18);
        acciones.invoke_movido("Acción y pingüino".into(), 0, 7);
        acciones.invoke_formato("negritas".into());
        assert!(datos.get_negritas() && !datos.get_guardado());
        assert!(acciones.invoke_tecla("z".into(), false, true));
        assert!(!datos.get_negritas());
        assert!(acciones.invoke_tecla("b".into(), false, true));
        assert_eq!(datos.get_tramos().row_data(0).unwrap().texto, "Acción");
        {
            let sesion = app.sesion.borrow();
            let p = sesion.as_ref().unwrap().actual.as_ref().unwrap();
            let yo = sesion.as_ref().unwrap().boveda.perfil().unwrap();
            let json = datos_pdf(&v.global::<Textos>(), &yo, p, &sesion.as_ref().unwrap().nota(&datos));
            assert_eq!(json["profesionista"]["nombre"], "Ada Inventada");
            assert!(pdf::crear(pdf::Plantilla::Nota, &json).unwrap().starts_with(b"%PDF"));
        }

        acciones.invoke_ir(Pantalla::Agenda);
        assert_eq!((datos.get_citas().row_count(), datos.get_dias().row_count()), (25, 7));

        // Todo responde al primer clic: menú, renglones, botones y citas.
        v.window().set_size(slint::LogicalSize::new(1280.0, 820.0));
        clic(&v, "Pacientes");
        assert_eq!(datos.get_pantalla(), Pantalla::Pacientes);
        acciones.invoke_buscar("zoe inventado".into());
        clic(&v, &encontrado.nombre);
        assert_eq!(datos.get_pantalla(), Pantalla::Nota);
        clic(&v, "Cursiva");
        assert!(datos.get_cursiva());
        clic(&v, "Agenda");
        let cita = datos.get_citas().iter().find(|c| c.minuto < 13 * 60).unwrap();
        clic(&v, &format!("{}, {}, {}", v.global::<Textos>().invoke_dia(cita.dia), cita.hora, cita.nombre));
        assert_eq!((datos.get_pantalla(), datos.get_paciente().uid), (Pantalla::Nota, cita.uid));

        // Bloquear no deja nada en la ventana, y lo escrito sigue ahí al volver.
        acciones.invoke_bloquear();
        assert_eq!((datos.get_nota().as_str(), datos.get_escrito().as_str()), ("", ""));
        assert_eq!((datos.get_tramos().row_count(), datos.get_pacientes().row_count()), (0, 0));
        acciones.invoke_abrir("equivocada".into());
        assert_eq!((datos.get_error().as_str(), datos.get_pantalla()), ("autenticacion", Pantalla::Acceso));
        acciones.invoke_abrir(CLAVE.into());
        acciones.invoke_paciente(encontrado.uid);
        assert_eq!(datos.get_nota(), "## **Acción** y pingüino");

        // Lo que el editor no sabe mostrar se edita como Markdown, sin perderlo.
        let tabla = "| a |\n|---|\n| b |";
        app.con(|_, s| s.boveda.guardar_nota(&s.actual.as_ref().unwrap().uid, tabla));
        let uid = datos.get_paciente().uid;
        acciones.invoke_paciente(uid);
        assert_eq!((datos.get_con_formato(), datos.get_nota().as_str()), (false, tabla));
        app.sesion.take(); // Windows no borra archivos abiertos
        std::fs::remove_dir_all(dir).unwrap();
    }
}
