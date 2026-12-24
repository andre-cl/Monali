//! Ventana de Monali Lite. Aquí solo se conecta la interfaz con `monali-nucleo`.
#![cfg_attr(windows, windows_subsystem = "windows")]

mod adjuntos;
mod cuenta;
mod expedientes;
mod lienzo;
mod llavero;
mod notas;
mod plantillas;
#[cfg(test)]
mod pruebas;
mod suspension;

use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Instant, SystemTime};

use jiff::{ToSpan, civil::Date};
use lienzo::Lienzo;
use monali_nucleo::base::{self, Boveda};
use monali_nucleo::cie::{Catalogo, Diagnostico};
use monali_nucleo::editor::{CURSIVA, Editor, NEGRITA, SALTO, Tipo};
use monali_nucleo::pacientes::Paciente;
use monali_nucleo::secciones;
use monali_nucleo::testigo::Testigo;
use monali_nucleo::{Error, Resultado, agenda, ejemplo};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use zeroize::Zeroizing;

slint::include_modules!();

struct Sesion {
    boveda: Boveda,
    pacientes: Vec<Paciente>,
    actual: Option<Paciente>,
    expediente: Option<secciones::Expediente>,
    /// La versión más nueva de cada sección del expediente abierto.
    secciones: BTreeMap<secciones::Seccion, secciones::Version>,
    /// Con quién se va a abrir un expediente de pareja o familia.
    elegidos: Vec<String>,
    /// Lo que se busca en esa pantalla o en el catálogo.
    buscado: String,
    agregados: Vec<Diagnostico>,
    hallados: Vec<Diagnostico>,
    cie10: Option<Catalogo>,
    /// Las del expediente abierto, de la más nueva a la más vieja.
    notas: Vec<monali_nucleo::notas::Nota>,
    /// La que se está escribiendo.
    nota: Option<notas::Abierta>,
    /// La que solo se puede leer.
    leida: Option<(monali_nucleo::notas::Nota, monali_nucleo::plantilla::Plantilla)>,
    /// Las del expediente abierto.
    tareas: Vec<monali_nucleo::tareas::Tarea>,
    /// La plantilla que se está viendo.
    vista: Option<monali_nucleo::plantillas::Version>,
    molde: Option<plantillas::Molde>,
    /// Hay algo escrito que todavía no está en el disco.
    pendiente: bool,
    /// El campo con formato a la vista cambió, y la nota todavía no lo sabe.
    tocado: bool,
    /// `None`: el campo trae algo que el editor no sabe mostrar y se edita como Markdown.
    editor: Option<Editor>,
    lunes: Date,
    salida: Option<expedientes::Salida>,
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

impl App {
    /// Corre `f` con la sesión abierta y muestra el error, si lo hay. Sin sesión no hace nada.
    fn con(&self, f: impl FnOnce(&Datos, &mut Sesion) -> Resultado<()>) -> bool {
        let Some(v) = self.ventana.upgrade() else { return false };
        let datos = v.global::<Datos>();
        let mut sesion = self.sesion.borrow_mut();
        let Some(s) = sesion.as_mut() else { return false };
        let resultado = f(&datos, s);
        match &resultado {
            Err(Error::Cie(linea)) => datos.set_numero(*linea as i32),
            Err(Error::Plantilla(_, campo)) => datos.set_numero(*campo as i32),
            _ => {}
        }
        datos.set_error(resultado.as_ref().err().map_or("", Error::codigo).into());
        resultado.is_ok()
    }

    fn entrar(&self, resultado: Resultado<Boveda>) {
        self.actividad(); // abrir o restaurar algo grande no es una suspensión
        let Some(v) = self.ventana.upgrade() else { return };
        let datos = v.global::<Datos>();
        let abierta = resultado.and_then(expedientes::sesion).inspect(|s| {
            s.boveda.atestiguar(&*self.testigo);
        });
        match abierta {
            Ok(s) => {
                *self.sesion.borrow_mut() = Some(s);
                datos.set_aviso("".into());
                self.revisar_respaldo();
                self.ver_lista();
            }
            Err(e) => {
                datos.set_aviso("".into());
                datos.set_error(e.codigo().into());
            }
        }
    }

    fn fallar(&self, codigo: &str) {
        if let Some(v) = self.ventana.upgrade() {
            v.global::<Datos>().set_error(codigo.into());
        }
    }

    /// Guarda lo escrito, si falta. `false` si no se pudo, o si hay un valor que no se puede guardar: quien
    /// llama no debe cambiar de pantalla.
    fn guardar(&self) -> bool {
        self.sin_valores_malos() && self.guardar_escrito()
    }

    fn guardar_escrito(&self) -> bool {
        self.guardar_nota()
            && self.apartar_anexo()
            && self.con(|datos, s| Self::guardar_seccion_abierta(datos, s).map(|_| ()))
    }

    /// Cada pocos segundos mientras se escribe: si el programa se cae, no se pierde más que eso.
    fn apartar(&self) {
        let datos = |v: Ventana| v.global::<Datos>().get_error();
        let error = self.ventana.upgrade().map(datos).unwrap_or_default();
        // Lo que se estaba avisando sigue a la vista; si esto falla, se ve lo nuevo.
        if self.guardar_nota() && self.apartar_anexo() && self.apartar_seccion() && !error.is_empty() {
            self.fallar(&error);
        }
    }

    fn ir(&self, pantalla: Pantalla) {
        if !self.puede_salir(expedientes::Salida::Ir(pantalla)) || !self.guardar() {
            return;
        }
        self.con(|datos, _| {
            datos.set_aviso("".into());
            Ok(())
        });
        match pantalla {
            Pantalla::Agenda => self.ver_semana(0),
            Pantalla::Ajustes => return self.ver_ajustes(),
            Pantalla::Bitacora => return self.ver_bitacora(),
            Pantalla::Plantillas => return self.ver_plantillas(),
            Pantalla::Pacientes => {
                self.revisar_respaldo();
                return self.ver_lista();
            }
            _ => {}
        }
        self.con(|datos, _| {
            datos.set_pantalla(pantalla);
            Ok(())
        });
    }

    /// Corre `f` en el editor y vuelve a dibujar. `true` en el resultado de `f` = el documento cambió.
    fn editar(&self, f: impl FnOnce(&mut Editor, &mut Lienzo) -> bool) {
        // Volver a dibujar no quita el error que se está mostrando.
        let mut error = SharedString::default();
        self.con(|datos, s| {
            error = datos.get_error();
            let Some(e) = &mut s.editor else { return Ok(()) };
            let mut lienzo = self.lienzo.borrow_mut();
            if f(e, &mut lienzo) {
                (s.pendiente, s.tocado) = (true, true);
                error = "".into();
                datos.set_guardado(false);
            }
            dibujar(datos, e, &mut lienzo);
            Ok(())
        });
        if !error.is_empty() {
            self.fallar(&error);
        }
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
        if self.solo_lectura() {
            return false;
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

    /// En una nota firmada se mueve el cursor y se copia, nada más.
    fn solo_lectura(&self) -> bool {
        self.ventana.upgrade().is_some_and(|v| v.global::<Datos>().get_solo_lectura())
    }

    fn formato(&self, comando: &str) {
        if self.solo_lectura() {
            return;
        }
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
    expedientes::conectar(&acciones, &app);
    notas::conectar(&acciones, &app);
    adjuntos::conectar(&acciones, &app);
    plantillas::conectar(&acciones, &app);
    al!(on_ejemplo, |app| {
        app.con(|_, s| {
            ejemplo::cargar(&s.boveda, 60)?;
            s.pacientes = s.boveda.pacientes()?;
            Ok(())
        });
        app.listar("");
    });
    al!(on_ir, |app, pantalla| app.ir(pantalla));
    al!(on_semana, |app, cambio| app.ver_semana(cambio));
    al!(on_editado, |app| {
        app.con(|datos, s| {
            (s.pendiente, s.tocado) = (true, s.nota.is_some());
            datos.set_guardado(false);
            Ok(())
        });
    });
    al!(on_reposo, |app| app.apartar());
    al!(on_escrito, |app, texto, cursor| {
        if app.solo_lectura() {
            return;
        }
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
        // Si lo escrito no se pudo guardar, o hay que preguntar por él, la ventana sigue abierta.
        let puede = || al_cerrar.puede_salir(expedientes::Salida::Cerrar) && al_cerrar.guardar();
        if al_cerrar.sesion.borrow().is_none() || puede() {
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
        assert_eq!(datos.get_pantalla(), Pantalla::Ficha);
        let expediente = datos.get_expedientes().row_data(0).unwrap().uid;
        acciones.invoke_expediente(expediente.clone());
        assert_eq!(datos.get_pantalla(), Pantalla::Expediente);
        let de_ejemplo = datos.get_notas().row_data(0).unwrap();
        acciones.invoke_abrir_nota(de_ejemplo.uid);
        assert!(datos.get_con_formato() && datos.get_tramos().row_count() > 3);
        acciones.invoke_pestana(Pestana::Notas);
        acciones.invoke_nueva_nota();

        // Todo lo escrito se reemplaza, y las negritas se ponen con el botón y con el teclado.
        acciones.invoke_escrito("Acción y pingüino".into(), 18);
        acciones.invoke_movido("Acción y pingüino".into(), 0, 7);
        acciones.invoke_formato("negritas".into());
        assert!(datos.get_negritas() && !datos.get_guardado());
        assert!(acciones.invoke_tecla("z".into(), false, true));
        assert!(!datos.get_negritas());
        assert!(acciones.invoke_tecla("b".into(), false, true));
        assert_eq!(datos.get_tramos().row_data(0).unwrap().texto, "Acción");
        app.guardar();
        assert!(app.pdf_de_la_nota().unwrap().starts_with(b"%PDF"));

        // Una firmada, con alerta y anexo, en un expediente de dos: el PDF lleva todo eso.
        let (mut de_dos, mut firmada) = Default::default();
        assert!(app.con(|_, s| {
            de_dos = s.boveda.nuevo_expediente(&[&s.pacientes[0].uid, &s.pacientes[1].uid])?;
            let v = s.boveda.plantillas()?.remove(2);
            let campos = serde_json::json!({ "nota": "Durmió **mejor**", "riesgo_suicida": true });
            let nota = monali_nucleo::notas::Borrador {
                uid: None,
                expediente: &de_dos,
                plantilla: &v.uid,
                version: v.numero,
                campos: campos.as_object().unwrap(),
            };
            firmada = s.boveda.firmar_nota(&nota)?;
            s.boveda.anexar(&firmada, "Faltó decir que había un *faro*")
        }));
        acciones.invoke_expediente(de_dos.into());
        acciones.invoke_abrir_nota(firmada.into());
        assert!(app.con(|_, s| {
            let (nota, plantilla) = s.leida.as_ref().unwrap();
            let yo = s.boveda.perfil()?;
            let dos = s.pacientes[..2].iter();
            let json = notas::datos_pdf(&v.global::<Textos>(), &yo, dos, plantilla, nota);
            assert_eq!(json["pacientes"][0]["nombre"], s.pacientes[0].nombre());
            assert_eq!(json["pacientes"][1]["nombre"], s.pacientes[1].nombre());
            assert_eq!(json["profesionista"]["nombre"], "Ada Inventada");
            let n = &json["notas"][0];
            assert_eq!(
                (n["sha256"].as_str().unwrap().len(), &n["sha256"]),
                (64, &nota.sha256.clone().into())
            );
            assert_eq!(n["meta"][1], "Firma verificada");
            assert!(n["campos"][0]["arbol"].to_string().contains("mejor"));
            assert_eq!(n["campos"][1]["texto"], "Sí (Alerta)");
            assert!(n["anexos"][0]["titulo"].as_str().unwrap().starts_with("Anexo del "));
            assert!(n["anexos"][0]["arbol"].to_string().contains("faro"));
            Ok(())
        }));
        let pdf = app.pdf_de_la_nota().unwrap();
        assert!(pdf.starts_with(b"%PDF"));
        if let Ok(carpeta) = std::env::var("MONALI_CAPTURAS") {
            std::fs::write(PathBuf::from(carpeta).join("nota-firmada.pdf"), pdf).unwrap();
        }

        acciones.invoke_ir(Pantalla::Agenda);
        assert_eq!((datos.get_citas().row_count(), datos.get_dias().row_count()), (25, 7));

        // Todo responde al primer clic: menú, renglones, botones y citas.
        v.window().set_size(slint::LogicalSize::new(1280.0, 820.0));
        clic(&v, "Pacientes");
        assert_eq!(datos.get_pantalla(), Pantalla::Pacientes);
        acciones.invoke_buscar("zoe inventado".into());
        clic(&v, &encontrado.nombre);
        assert_eq!(datos.get_pantalla(), Pantalla::Ficha);
        clic(&v, &format!("Individual, desde {}", datos.get_alta()));
        assert_eq!(datos.get_pantalla(), Pantalla::Expediente);
        clic(&v, "Nueva nota");
        clic(&v, "Cursiva");
        assert!(datos.get_cursiva());
        clic(&v, "Agenda");
        let cita = datos.get_citas().iter().find(|c| c.minuto < 13 * 60).unwrap();
        clic(&v, &format!("{}, {}, {}", v.global::<Textos>().invoke_dia(cita.dia), cita.hora, cita.nombre));
        assert_eq!((datos.get_pantalla(), datos.get_paciente()), (Pantalla::Ficha, cita.uid));

        // Bloquear no deja nada en la ventana, y lo escrito sigue ahí al volver.
        acciones.invoke_bloquear();
        assert_eq!((datos.get_nota().as_str(), datos.get_escrito().as_str()), ("", ""));
        assert_eq!((datos.get_tramos().row_count(), datos.get_pacientes().row_count()), (0, 0));
        acciones.invoke_abrir("equivocada".into());
        assert_eq!((datos.get_error().as_str(), datos.get_pantalla()), ("autenticacion", Pantalla::Acceso));
        acciones.invoke_abrir(CLAVE.into());
        acciones.invoke_expediente(expediente.clone());
        let escrita = datos.get_notas().iter().find(|n| n.nombre.ends_with("Acción y pingüino")).unwrap();
        acciones.invoke_abrir_nota(escrita.uid);
        assert_eq!(datos.get_nota(), "**Acción** y pingüino");

        // Lo que el editor no sabe mostrar se edita como Markdown, sin perderlo.
        let tabla = "| a |\n|---|\n| b |";
        pruebas::poner_nota(&app, &expediente, tabla);
        acciones.invoke_expediente(expediente);
        acciones.invoke_abrir_nota(datos.get_notas().row_data(0).unwrap().uid);
        assert_eq!((datos.get_con_formato(), datos.get_nota().as_str()), (false, tabla));
        app.sesion.take(); // Windows no borra archivos abiertos
        std::fs::remove_dir_all(dir).unwrap();
    }
}
