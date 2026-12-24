//! La ventana de punta a punta, sin pantalla: teclado, nombres accesibles, cuenta, bloqueo y respaldos.
//!
//! Con `MONALI_CAPTURAS=<carpeta>` deja ahí una imagen de cada pantalla (`.ppm`), con datos inventados.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::{Duration, Instant, SystemTime};

use i_slint_backend_testing::{
    AccessibleRole, ElementHandle, ElementRoot, TestingBackend, TestingBackendOptions,
};
use monali_nucleo::testigo::Apunte;
use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, LogicalSize, Model, SharedString};

use super::cuenta::GRUPOS;
use super::*;

pub const CLAVE: &str = "girasol tranvía cuaderno lluvia 41";
const OTRA: &str = "77 pingüinos leen bajo un alero";
const TERCERA: &str = "marea violín escalera cobre 58";
const NOTA: &str = "Habló de su mudanza al faro sintético";

/// Un solo clic de ratón en el centro de lo que se llama `nombre`.
pub fn clic(v: &Ventana, nombre: &str) {
    let e = ElementHandle::find_by_accessible_label(v, nombre).next();
    let e = e.unwrap_or_else(|| panic!("no está «{nombre}»"));
    let (p, t) = (e.absolute_position(), e.size());
    let position = LogicalPosition::new(p.x + t.width / 2.0, p.y + t.height / 2.0);
    let button = PointerEventButton::Left;
    v.window().dispatch_event(WindowEvent::PointerMoved { position });
    v.window().dispatch_event(WindowEvent::PointerPressed { position, button });
    v.window().dispatch_event(WindowEvent::PointerReleased { position, button });
}

fn pulsar(v: &Ventana, tecla: impl Into<SharedString>) {
    let text = tecla.into();
    v.window().dispatch_event(WindowEvent::KeyPressed { text: text.clone() });
    v.window().dispatch_event(WindowEvent::KeyReleased { text });
}

fn escribir(v: &Ventana, texto: &str) {
    texto.chars().for_each(|c| pulsar(v, c));
}

/// Cómo se llama lo que tiene el foco del teclado.
fn enfocado(v: &Ventana) -> Option<String> {
    use i_slint_core::accessibility::AccessibleStringProperty::Label;
    use i_slint_core::item_tree::ParentItemTraversalMode::StopAtPopups;
    let ventana = i_slint_core::window::WindowInner::from_pub(v.window());
    let mut item = ventana.focus_item.borrow().upgrade()?;
    loop {
        match item.accessible_string_property(Label) {
            Some(nombre) if !nombre.is_empty() => return Some(nombre.into()),
            _ => item = item.parent_item(StopAtPopups)?,
        }
    }
}

/// Avanza con el tabulador hasta `nombre`.
fn ir(v: &Ventana, nombre: &str) {
    for _ in 0..80 {
        if enfocado(v).as_deref() == Some(nombre) {
            return;
        }
        pulsar(v, Key::Tab);
    }
    panic!("el tabulador no llega a «{nombre}»");
}

fn teclear_en(v: &Ventana, nombre: &str, texto: &str) {
    ir(v, nombre);
    escribir(v, texto);
}

fn oprimir(v: &Ventana, nombre: &str) {
    ir(v, nombre);
    pulsar(v, Key::Return);
}

/// Lo que se usa en esta pantalla. Todo tiene nombre y cabe en la ventana.
fn controles(v: &Ventana, pantalla: &str) -> BTreeSet<String> {
    use AccessibleRole::{Button, Checkbox, Combobox, List, TextInput};
    let tamano = v.window().size().to_logical(v.window().scale_factor());
    let mut nombres = BTreeSet::new();
    for e in v.root_element().query_descendants().find_all() {
        if !matches!(e.accessible_role(), Some(Button | Checkbox | Combobox | List | TextInput)) {
            continue;
        }
        let nombre = e.accessible_label().unwrap_or_default();
        assert!(!nombre.is_empty(), "{pantalla}: hay un {:?} sin nombre", e.accessible_role());
        let (p, t) = (e.absolute_position(), e.size());
        let cabe =
            p.x >= 0.0 && p.y >= 0.0 && p.x + t.width <= tamano.width && p.y + t.height <= tamano.height;
        assert!(cabe, "{pantalla}: «{nombre}» no cabe: {p:?} {t:?}");
        nombres.insert(nombre.to_string());
    }
    assert!(!nombres.is_empty(), "{pantalla}: vacía");
    nombres
}

/// Recorre la pantalla con el tabulador, y la revisa también en la ventana más chica y en inglés.
fn recorrer(v: &Ventana, pantalla: &str) {
    let mut faltan = controles(v, pantalla);
    for _ in 0..100 {
        if let Some(nombre) = enfocado(v) {
            faltan.remove(&nombre);
        }
        pulsar(v, Key::Tab);
    }
    assert!(faltan.is_empty(), "{pantalla}: el tabulador no llega a {faltan:?}");
    captura(v, pantalla);
    let grande = v.window().size();
    v.window().set_size(LogicalSize::new(900.0, 680.0));
    controles(v, pantalla);
    slint::select_bundled_translation("en").unwrap();
    controles(v, pantalla);
    captura(v, &format!("{pantalla}-chica-en"));
    slint::select_bundled_translation("").unwrap();
    v.window().set_size(grande);
}

fn captura(v: &Ventana, nombre: &str) {
    let Ok(carpeta) = std::env::var("MONALI_CAPTURAS") else { return };
    let imagen = v.window().take_snapshot().unwrap();
    let mut ppm = format!("P6\n{} {}\n255\n", imagen.width(), imagen.height()).into_bytes();
    imagen.as_slice().iter().for_each(|p| ppm.extend([p.r, p.g, p.b]));
    std::fs::write(Path::new(&carpeta).join(format!("{nombre}.ppm")), ppm).unwrap();
}

/// Un llavero de mentira: ninguna prueba toca el de este equipo.
#[derive(Clone, Default)]
pub struct Mentira(Rc<RefCell<BTreeMap<String, String>>>);

impl Testigo for Mentira {
    fn leer(&self, nombre: &str) -> Apunte {
        self.0.borrow().get(nombre).cloned().map_or(Apunte::NoHay, Apunte::Hay)
    }

    fn escribir(&self, nombre: &str, renglon: &str) -> bool {
        self.0.borrow_mut().insert(nombre.into(), renglon.into());
        true
    }
}

struct Carpetas(PathBuf);

impl Carpetas {
    fn nuevas(nombre: &str) -> Self {
        let raiz = std::env::temp_dir().join(format!("monali-lite-{nombre}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&raiz);
        for c in ["datos", "usb", "kit"] {
            std::fs::create_dir_all(raiz.join(c)).unwrap();
        }
        Self(raiz)
    }

    fn de(&self, nombre: &str) -> PathBuf {
        self.0.join(nombre)
    }
}

fn abrir_ventana(dir: PathBuf) -> (Ventana, Rc<App>) {
    abrir_con_llavero(dir, &Mentira::default())
}

fn abrir_con_llavero(dir: PathBuf, llavero: &Mentira) -> (Ventana, Rc<App>) {
    let (v, app) = montar(dir, Box::new(llavero.clone())).unwrap();
    slint::select_bundled_translation("").unwrap();
    v.window().set_size(LogicalSize::new(1280.0, 820.0));
    v.show().unwrap();
    v.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    (v, app)
}

fn plataforma() {
    slint::platform::set_platform(Box::new(TestingBackend::new(TestingBackendOptions {
        mock_time: true,
        threading: false,
        renderer_name: Some("software".into()),
    })))
    .unwrap();
}

/// Guarda el PDF y teclea el grupo que pide la pantalla. Devuelve la llave como se imprime.
fn terminar_kit(v: &Ventana, app: &App, ruta: &Path) -> String {
    app.guardar_kit_en(ruta);
    assert!(std::fs::read(ruta).unwrap().starts_with(b"%PDF"));
    if let Ok(carpeta) = std::env::var("MONALI_CAPTURAS") {
        std::fs::copy(ruta, Path::new(&carpeta).join("kit.pdf")).unwrap();
    }
    let texto = app.kit_en_tramite().unwrap();
    let grupo = v.global::<Datos>().get_kit_grupo() as usize;
    let campo = format!("Grupo {grupo}");
    teclear_en(v, &campo, "ZZZZ");
    pulsar(v, Key::Return);
    assert_eq!(v.global::<Datos>().get_error(), "grupo");
    ir(v, &campo);
    (0..4).for_each(|_| pulsar(v, Key::Backspace));
    escribir(v, &texto.split('-').nth(grupo - 1).unwrap().to_lowercase());
    pulsar(v, Key::Return);
    assert_eq!(v.global::<Datos>().get_error(), "");
    texto
}

/// Ningún archivo de estas carpetas trae estos textos en claro.
fn nada_legible(carpetas: &[PathBuf], textos: &[&str]) {
    for c in carpetas {
        for entrada in std::fs::read_dir(c).unwrap() {
            let ruta = entrada.unwrap().path();
            // Windows no deja leerlos mientras están tomados: uno va vacío y el otro es el índice del WAL.
            let nombre = ruta.to_string_lossy();
            if cfg!(windows) && (nombre.ends_with("candado") || nombre.ends_with("-shm")) {
                continue;
            }
            let datos = std::fs::read(&ruta).unwrap();
            for t in textos {
                let utf16: Vec<u8> = t.encode_utf16().flat_map(u16::to_le_bytes).collect();
                for aguja in [t.as_bytes(), utf16.as_slice()] {
                    assert!(!datos.windows(aguja.len()).any(|w| w == aguja), "{ruta:?} trae «{t}»");
                }
            }
        }
    }
}

#[test]
fn la_cuenta_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("cuenta");
    let datos_en = c.de("datos");
    std::fs::write(datos_en.join("monali-lite.sqlite3"), b"del prototipo").unwrap();
    let (v, app) = abrir_ventana(datos_en.clone());
    let d = v.global::<Datos>();

    // Alta: nada en el disco hasta probar que la llave se guardó.
    assert_eq!((d.get_pantalla(), d.get_hay_prototipo()), (Pantalla::Alta, true));
    recorrer(&v, "alta");
    oprimir(&v, "Continuar");
    assert_eq!(d.get_error(), "nombre");
    teclear_en(&v, "Tu nombre", "Ada Inventada");
    teclear_en(&v, "Contraseña nueva", "adainventada");
    assert!(d.get_puntos() < 3, "el nombre propio no hace fuerte a una contraseña");
    teclear_en(&v, "Repite la contraseña", "adainventada");
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "clave_debil");
    captura(&v, "alta-error");
    teclear_en(&v, "Contraseña nueva", CLAVE);
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "clave_debil", "Intro en el primer campo solo avanza");
    ir(&v, "Contraseña nueva");
    v.window().dispatch_event(WindowEvent::KeyPressed { text: Key::Control.into() });
    pulsar(&v, "a");
    v.window().dispatch_event(WindowEvent::KeyReleased { text: Key::Control.into() });
    escribir(&v, CLAVE);
    assert_eq!(d.get_puntos(), 4);
    oprimir(&v, "Continuar");
    assert_eq!(d.get_error(), "no_coincide");
    ir(&v, "Repite la contraseña");
    (0..12).for_each(|_| pulsar(&v, Key::Backspace));
    escribir(&v, CLAVE);
    pulsar(&v, Key::Return);
    assert_eq!((d.get_error().as_str(), d.get_pantalla()), ("", Pantalla::Kit));
    recorrer(&v, "kit-guardar");
    app.confirmar_kit("AAAA"); // sin haberlo guardado no se puede seguir
    assert_eq!((d.get_error().as_str(), base::existe(&datos_en)), ("grupo", false));
    app.guardar_kit_en(&c.de("no-existe").join("kit.pdf"));
    assert_eq!((d.get_error().as_str(), d.get_kit_guardado()), ("archivo", false));
    app.guardar_kit_en(&c.de("kit").join("uno.pdf"));
    recorrer(&v, "kit-confirmar");
    assert!(!base::existe(&datos_en));
    let kit = terminar_kit(&v, &app, &c.de("kit").join("uno.pdf"));
    assert_eq!((d.get_pantalla(), base::existe(&datos_en)), (Pantalla::Pacientes, true));
    assert_eq!(std::fs::read(datos_en.join("monali-lite.sqlite3")).unwrap(), b"del prototipo");

    // Todas las pantallas con sesión.
    recorrer(&v, "pacientes-vacio");
    v.global::<Acciones>().invoke_ejemplo();
    recorrer(&v, "pacientes");
    oprimir(&v, "Ajustes");
    recorrer(&v, "ajustes-perfil");
    teclear_en(&v, "Cédula profesional", "12");
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "cedula");
    teclear_en(&v, "Cédula profesional", "34567");
    teclear_en(&v, "Nombre del consultorio", "Consultorio Inventado");
    oprimir(&v, "Guardar");
    assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), ("", "perfil"));
    assert_eq!(d.get_perfil().cedula, "1234567");
    captura(&v, "ajustes-perfil-guardado");

    // Contraseña.
    oprimir(&v, "Contraseña");
    recorrer(&v, "ajustes-clave");
    teclear_en(&v, "Contraseña actual", "no es esta");
    teclear_en(&v, "Contraseña nueva", OTRA);
    teclear_en(&v, "Repite la contraseña", OTRA);
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "autenticacion");
    ir(&v, "Contraseña actual");
    (0..10).for_each(|_| pulsar(&v, Key::Backspace));
    escribir(&v, CLAVE);
    oprimir(&v, "Cambiar la contraseña");
    assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), ("", "clave"));
    captura(&v, "ajustes-clave-cambiada");

    // Llave nueva: cancelar deja la anterior; terminar la jubila.
    oprimir(&v, "Llave");
    recorrer(&v, "ajustes-llave");
    teclear_en(&v, "Contraseña actual", OTRA);
    pulsar(&v, Key::Return);
    assert_eq!((d.get_pantalla(), d.get_kit_reemplaza()), (Pantalla::Kit, true));
    captura(&v, "kit-reemplazo");
    oprimir(&v, "Cancelar");
    assert_eq!((d.get_pantalla(), d.get_seccion()), (Pantalla::Ajustes, Seccion::Kit));

    oprimir(&v, "Bloqueo");
    recorrer(&v, "ajustes-bloqueo");
    ir(&v, "Bloquear después de");
    pulsar(&v, Key::DownArrow);
    assert_eq!((d.get_aviso().as_str(), d.get_ajustes().bloqueo), ("ajustes", 1), "de 5 a 10 minutos");

    oprimir(&v, "Bitácora");
    recorrer(&v, "bitacora");
    let todos = d.get_sucesos().row_count();
    teclear_en(&v, "Desde (día/mes/año)", "ayer");
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "fecha");
    oprimir(&v, "Quitar filtros");
    assert_eq!((d.get_error().as_str(), d.get_sucesos().row_count()), ("", todos));
    teclear_en(&v, "Desde (día/mes/año)", "01/01/2100");
    pulsar(&v, Key::Return);
    assert_eq!(d.get_sucesos().row_count(), 0);
    oprimir(&v, "Quitar filtros");
    ir(&v, "Mostrar");
    pulsar(&v, Key::DownArrow);
    let accesos = d.get_sucesos().iter().map(|s| s.accion.to_string()).collect::<Vec<_>>();
    assert!(!accesos.is_empty() && accesos.iter().all(|a| a.starts_with("auth.")), "{accesos:?}");
    oprimir(&v, "Verificar");
    assert_eq!(d.get_bitacora_estado(), "integra");
    captura(&v, "bitacora-verificada");

    // Olvidó la contraseña: la llave impresa abre, y después de usarla ya no.
    oprimir(&v, "Bloquear");
    assert_eq!(d.get_pantalla(), Pantalla::Acceso);
    assert_eq!((d.get_perfil().nombre.as_str(), d.get_sucesos().row_count()), ("", 0));
    recorrer(&v, "acceso");
    teclear_en(&v, "Contraseña", CLAVE);
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "autenticacion");
    captura(&v, "acceso-error");
    oprimir(&v, "Olvidé mi contraseña");
    recorrer(&v, "recuperar");
    teclear_en(&v, "Llave de recuperación", "1234");
    pulsar(&v, Key::Return);
    assert_eq!(d.get_error(), "formato");
    (0..4).for_each(|_| pulsar(&v, Key::Backspace));
    escribir(&v, &kit);
    oprimir(&v, "Continuar");
    assert_eq!((d.get_error().as_str(), d.get_pantalla()), ("", Pantalla::ClaveNueva));
    recorrer(&v, "clave-nueva");
    teclear_en(&v, "Contraseña nueva", TERCERA);
    teclear_en(&v, "Repite la contraseña", TERCERA);
    pulsar(&v, Key::Return);
    let kit_2 = terminar_kit(&v, &app, &c.de("kit").join("dos.pdf"));
    assert_eq!((d.get_pantalla(), d.get_aviso().as_str()), (Pantalla::Pacientes, "recuperada"));
    captura(&v, "recuperada");
    v.global::<Acciones>().invoke_bloquear();
    app.abrir(OTRA);
    assert_eq!(d.get_error(), "autenticacion");
    app.abrir_con_kit(&kit);
    assert_eq!((d.get_error().as_str(), d.get_pantalla()), ("autenticacion", Pantalla::Acceso));
    app.abrir(TERCERA);
    assert_eq!(d.get_pantalla(), Pantalla::Pacientes);

    let de_la_llave =
        [kit.as_str(), &kit_2, &kit.replace('-', ""), &kit_2.replace('-', "")].map(str::to_owned);
    // Tal como los escribe `ejemplo`. Uno de tres letras puede salir por azar en lo cifrado.
    let de_ejemplo = ["María José", "Benjamín", "Calle Inventada", "@ejemplo.mx"];
    let mut buscados = vec!["Ada Inventada", "Consultorio Inventado", CLAVE, OTRA, TERCERA];
    buscados.extend(de_ejemplo);
    buscados.extend(de_la_llave.iter().map(String::as_str));
    nada_legible(std::slice::from_ref(&datos_en), &buscados);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

#[test]
fn bloqueo_y_respaldos() {
    plataforma();
    let c = Carpetas::nuevas("respaldos");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    app.alta("Ada Inventada", CLAVE, CLAVE);
    let kit = terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    acciones.invoke_ejemplo();
    let paciente = d.get_pacientes().row_data(0).unwrap();
    acciones.invoke_paciente(paciente.uid.clone());
    let expediente = d.get_expedientes().row_data(0).unwrap().uid;

    // Sin usarla, guarda lo escrito y se bloquea; con uso, no.
    let escribe = |texto: &str| {
        acciones.invoke_expediente(expediente.clone());
        acciones.invoke_escrito(texto.into(), texto.len() as i32);
        assert!(!d.get_guardado());
    };
    escribe(NOTA);
    let (ahora, pared) = (Instant::now(), SystemTime::now());
    app.revisar_tiempo(ahora + Duration::from_secs(4 * 60), pared);
    assert_eq!(d.get_pantalla(), Pantalla::Expediente);
    app.revisar_tiempo(ahora + Duration::from_secs(5 * 60 + 5), pared);
    assert_eq!((d.get_pantalla(), d.get_aviso().as_str()), (Pantalla::Acceso, "inactividad"));
    assert_eq!((d.get_escrito().as_str(), d.get_de_quien().as_str()), ("", ""));
    assert!(app.sesion.borrow().is_none());
    captura(&v, "acceso-inactividad");
    app.abrir(CLAVE);
    acciones.invoke_expediente(expediente.clone());
    assert_eq!(d.get_nota().trim_start_matches("## "), NOTA); // el primer renglón era un título

    // El teclado y el ratón cuentan como uso.
    let antes = app.reloj.get().0;
    std::thread::sleep(Duration::from_millis(2));
    pulsar(&v, "x");
    let tecla = app.reloj.get().0;
    assert!(tecla > antes);
    std::thread::sleep(Duration::from_millis(2));
    v.window().dispatch_event(WindowEvent::PointerMoved { position: LogicalPosition::new(400.0, 300.0) });
    i_slint_backend_testing::mock_elapsed_time(Duration::from_millis(1));
    assert!(app.reloj.get().0 > tecla);

    // La computadora se suspendió: con aviso del sistema, o al notar que el reloj saltó.
    escribe("Algo a medias");
    acciones.invoke_suspender();
    assert_eq!((d.get_pantalla(), d.get_aviso().as_str()), (Pantalla::Acceso, "suspension"));
    app.abrir(CLAVE);
    app.actividad();
    app.revisar_tiempo(Instant::now(), SystemTime::now() + Duration::from_secs(3600));
    assert_eq!((d.get_pantalla(), d.get_aviso().as_str()), (Pantalla::Acceso, "suspension"));

    // Un trámite a medias tampoco se queda abierto.
    app.actividad();
    app.abrir_con_kit(&kit);
    assert_eq!(d.get_pantalla(), Pantalla::ClaveNueva);
    acciones.invoke_suspender();
    assert!(app.recuperada.borrow().is_none());
    assert_eq!(d.get_pantalla(), Pantalla::Acceso);
    app.abrir_con_kit(&kit);
    let (ahora, pared) = (Instant::now(), SystemTime::now());
    app.revisar_tiempo(ahora + Duration::from_secs(4 * 60), pared);
    assert_eq!(d.get_pantalla(), Pantalla::ClaveNueva);
    app.revisar_tiempo(ahora + Duration::from_secs(5 * 60 + 5), pared);
    assert!(app.recuperada.borrow().is_none());
    assert_eq!(d.get_pantalla(), Pantalla::Acceso);

    // Quien ya había elegido 10 minutos se queda con 10.
    app.abrir(CLAVE);
    app.con(|_, s| {
        s.boveda.guardar_ajustes(&monali_nucleo::perfil::Ajustes { bloqueo: 10, ..Default::default() })
    });
    app.revisar_tiempo(Instant::now() + Duration::from_secs(9 * 60), SystemTime::now());
    assert!(app.sesion.borrow().is_some());
    app.revisar_tiempo(Instant::now() + Duration::from_secs(10 * 60 + 5), SystemTime::now());
    assert!(app.sesion.borrow().is_none());

    // Si no se puede guardar, no se pierde lo escrito: sigue abierta y lo dice.
    app.abrir(CLAVE);
    escribe(NOTA);
    let uid =
        app.sesion.borrow_mut().as_mut().unwrap().expediente.as_mut().map(|e| std::mem::take(&mut e.uid));
    acciones.invoke_bloquear();
    assert_eq!((d.get_pantalla(), d.get_escrito().as_str()), (Pantalla::Expediente, NOTA));
    assert_ne!(d.get_error(), "");
    app.sesion.borrow_mut().as_mut().unwrap().expediente.as_mut().unwrap().uid = uid.unwrap();

    // Respaldar a mano, y solo al cerrar.
    d.set_seccion(Seccion::Respaldos);
    acciones.invoke_ir(Pantalla::Ajustes);
    recorrer(&v, "respaldos-sin-carpeta");
    app.respaldar();
    assert_eq!(d.get_error(), "sin_carpeta");
    app.con_carpeta(c.de("usb").to_str().unwrap());
    app.con(|datos, _| {
        // La carpeta temporal cambia en cada equipo; en la captura va una inventada.
        let real = datos.get_ajustes();
        datos.set_ajustes(Ajustes { carpeta: "/media/usb/Respaldos".into(), ..real.clone() });
        captura(&v, "respaldos");
        datos.set_ajustes(real);
        Ok(())
    });
    recorrer(&v, "respaldos-con-carpeta");
    oprimir(&v, "Respaldar ahora");
    assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), ("", "respaldo"));
    assert_ne!(d.get_ultimo_respaldo(), "");
    let en_usb = || std::fs::read_dir(c.de("usb")).unwrap().map(|e| e.unwrap().path()).collect::<Vec<_>>();
    assert_eq!(en_usb().len(), 1);
    app.con(|_, s| s.boveda.guardar_nota(&expediente, NOTA));
    app.despedirse();
    assert_eq!(en_usb().len(), 2, "al cerrar, si algo cambió");
    app.abrir(CLAVE);
    app.despedirse();
    assert_eq!(en_usb().len(), 2, "sin cambios no hace falta otro");

    // Sin la carpeta, cierra igual y lo dice al volver.
    let guardados = en_usb();
    std::fs::rename(c.de("usb"), c.de("lejos")).unwrap();
    app.abrir(CLAVE);
    app.con(|_, s| s.boveda.guardar_nota(&expediente, "otra cosa"));
    app.despedirse();
    app.abrir(CLAVE);
    assert!(d.get_respaldo_urge());
    recorrer(&v, "respaldo-urge");
    std::fs::rename(c.de("lejos"), c.de("usb")).unwrap();
    nada_legible(
        &[c.de("datos"), c.de("usb")],
        &["Ada Inventada", CLAVE, NOTA, "faro", &kit, &paciente.nombre],
    );

    // En otra computadora: se comprueba antes de escribir, y queda igual.
    let otra = c.de("otra");
    let (v2, app2) = abrir_ventana(otra.clone());
    let d2 = v2.global::<Datos>();
    oprimir(&v2, "Restaurar un respaldo");
    recorrer(&v2, "restaurar");
    app2.restaurar(CLAVE);
    assert_eq!(d2.get_error(), "respaldo_formato");
    let respaldo = guardados.iter().max().unwrap();
    app2.con_respaldo(respaldo);
    captura(&v2, "restaurar-elegido");
    teclear_en(&v2, "Contraseña o llave de recuperación", OTRA);
    pulsar(&v2, Key::Return);
    assert_eq!((d2.get_error().as_str(), base::existe(&otra)), ("autenticacion", false));
    teclear_en(&v2, "Contraseña o llave de recuperación", &kit);
    oprimir(&v2, "Restaurar");
    assert_eq!((d2.get_error().as_str(), d2.get_aviso().as_str()), ("", "restaurado"));
    captura(&v2, "restaurado");
    v2.global::<Acciones>().invoke_expediente(expediente);
    assert_eq!(d2.get_nota().trim_start_matches("## "), NOTA);

    app.sesion.take(); // Windows no borra archivos abiertos
    app2.sesion.take();
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Vacía el campo enfocado y escribe otra cosa.
fn reemplazar(v: &Ventana, nombre: &str, texto: &str) {
    ir(v, nombre);
    v.window().dispatch_event(WindowEvent::KeyPressed { text: Key::Control.into() });
    pulsar(v, "a");
    v.window().dispatch_event(WindowEvent::KeyReleased { text: Key::Control.into() });
    pulsar(v, Key::Backspace);
    escribir(v, texto);
}

fn nombres(m: slint::ModelRc<Fila>) -> Vec<String> {
    m.iter().map(|f| f.nombre.to_string()).collect()
}

#[test]
fn pacientes_y_expediente_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("pacientes");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let codigos = || (d.get_error().to_string(), d.get_aviso().to_string());
    let dice = |error: &str, aviso: &str| assert_eq!(codigos(), (error.into(), aviso.into()));
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));

    // Alta, con cada error y sin perder lo escrito.
    oprimir(&v, "Nuevo paciente");
    recorrer(&v, "paciente-nuevo");
    teclear_en(&v, "Nombres", "Zoraida");
    pulsar(&v, Key::Return);
    dice("paciente_nombre", "");
    teclear_en(&v, "Apellidos", "Ñúñez Farol");
    teclear_en(&v, "Fecha de nacimiento", "31/12/56");
    pulsar(&v, Key::Return);
    dice("fecha", "");
    reemplazar(&v, "Fecha de nacimiento", "31/12/1956");
    ir(&v, "Sexo");
    pulsar(&v, Key::DownArrow);
    teclear_en(&v, "Teléfono", "55 1234 5678");
    teclear_en(&v, "Correo", "Zoraida@Ejemplo.mx");
    teclear_en(&v, "CURP", "gode561231hdfrrn01");
    teclear_en(&v, "Enlace fijo (https)", "https://ejemplo.mx/sala-zoraida");
    teclear_en(&v, "Domicilio", "Calle Inventada 7");
    pulsar(&v, Key::Return);
    dice("curp_digito", "");
    recorrer(&v, "paciente-error");
    reemplazar(&v, "CURP", "gode561231hdfrrn00");
    oprimir(&v, "Dar de alta");
    dice("", "paciente");
    let zoraida = d.get_paciente();
    let f = d.get_ficha();
    assert_eq!((d.get_pantalla(), f.sexo, f.curp.as_str()), (Pantalla::Ficha, 1, "GODE561231HDFRRN00"));
    assert_eq!((f.email.as_str(), f.nacimiento.as_str()), ("zoraida@ejemplo.mx", "31/12/1956"));
    recorrer(&v, "ficha-sin-expediente");

    // Alguien que se parece: se corrige sin volver a escribir, o se crea de todos modos.
    oprimir(&v, "Volver a pacientes");
    oprimir(&v, "Nuevo paciente");
    teclear_en(&v, "Nombres", "zoraida");
    teclear_en(&v, "Apellidos", "nunez farol");
    pulsar(&v, Key::Return);
    dice("", "");
    assert_eq!((d.get_pantalla(), nombres(d.get_parecidos()).len()), (Pantalla::Formulario, 1));
    recorrer(&v, "paciente-parecido");
    oprimir(&v, "Corregir datos");
    assert_eq!(enfocado(&v).as_deref(), Some("Nombres"));
    oprimir(&v, "Dar de alta");
    assert_eq!(nombres(d.get_parecidos()).len(), 1, "lo escrito sigue ahí");
    oprimir(&v, "Crear de todos modos");
    dice("", "paciente");
    assert_ne!(d.get_paciente(), zoraida);
    let doble = d.get_paciente();

    // Editar.
    oprimir(&v, "Editar datos");
    reemplazar(&v, "Nombres", "Eleuteria");
    oprimir(&v, "Guardar");
    dice("", "ficha");
    assert_eq!(d.get_nombre(), "Eleuteria nunez farol");

    // La lista: se busca por lo que sea y se recorre con las flechas.
    acciones.invoke_ejemplo();
    oprimir(&v, "Volver a pacientes");
    assert_eq!(d.get_total(), 62);
    for buscado in ["NUÑEZ farol", "1234-56", "gode5612"] {
        reemplazar(&v, "Buscar por nombre, teléfono o CURP", buscado);
        assert!(d.get_pacientes().iter().any(|p| p.uid == zoraida), "{buscado}");
    }
    reemplazar(&v, "Buscar por nombre, teléfono o CURP", "nunez farol");
    assert_eq!(nombres(d.get_pacientes()), ["Eleuteria nunez farol", "Zoraida Ñúñez Farol"]);
    recorrer(&v, "pacientes-buscar");
    ir(&v, "Lista de pacientes");
    [Key::End, Key::Home, Key::DownArrow, Key::DownArrow].into_iter().for_each(|t| pulsar(&v, t));
    pulsar(&v, Key::Return);
    assert_eq!((d.get_pantalla(), d.get_paciente()), (Pantalla::Ficha, zoraida.clone()));

    // Archivar pide confirmar, y se deshace.
    oprimir(&v, "Archivar");
    recorrer(&v, "ficha-archivar");
    oprimir(&v, "Sí, archivar");
    dice("", "archivado");
    recorrer(&v, "ficha-archivada");
    oprimir(&v, "Volver a pacientes");
    assert!(!d.get_pacientes().iter().any(|p| p.uid == zoraida));
    ir(&v, "Ver archivados");
    pulsar(&v, " ");
    assert_eq!(nombres(d.get_pacientes()), ["Zoraida Ñúñez Farol"]);
    recorrer(&v, "pacientes-archivados");
    acciones.invoke_paciente(zoraida.clone());
    oprimir(&v, "Volver a activos");
    dice("", "activo");
    d.set_archivados(false);

    // El individual, y uno de familia.
    oprimir(&v, "Abrir expediente");
    dice("", "expediente");
    assert_eq!((d.get_pantalla(), d.get_de_quien().as_str()), (Pantalla::Expediente, "Zoraida Ñúñez Farol"));
    oprimir(&v, "Volver a la ficha");
    assert!(d.get_tiene_individual());
    let individual = d.get_expedientes().row_data(0).unwrap().uid;
    oprimir(&v, "Expediente de pareja o familia");
    recorrer(&v, "familia-vacia");
    teclear_en(&v, "Buscar por nombre, teléfono o CURP", "nunez farol");
    assert_eq!(nombres(d.get_candidatos()), ["Eleuteria nunez farol"], "sin quien ya está");
    oprimir(&v, "Pacientes que puedes agregar");
    oprimir(&v, "Elegidos");
    assert!(nombres(d.get_elegidos()).is_empty(), "también se quita");
    oprimir(&v, "Pacientes que puedes agregar");
    reemplazar(&v, "Buscar por nombre, teléfono o CURP", "z");
    recorrer(&v, "familia");
    oprimir(&v, "Abrir expediente");
    assert!(d.get_de_quien().contains("Eleuteria") && d.get_de_quien().contains("Zoraida"));
    oprimir(&v, "Volver a la ficha");
    assert_eq!(d.get_expedientes().row_count(), 2);
    recorrer(&v, "ficha");

    // Las secciones: cada vez que se guarda queda una versión, y las de antes se consultan.
    acciones.invoke_expediente(individual.clone());
    recorrer(&v, "expediente-notas");
    oprimir(&v, "Historia clínica");
    recorrer(&v, "seccion-vacia");
    oprimir(&v, "Editar");
    assert_eq!(enfocado(&v).as_deref(), Some("Texto"));
    escribir(&v, "Creció en Tepoztlán");
    recorrer(&v, "seccion-editar");
    oprimir(&v, "Guardar versión nueva");
    dice("", "seccion");
    oprimir(&v, "Editar");
    oprimir(&v, "Guardar versión nueva");
    dice("", "sin_cambios");
    oprimir(&v, "Editar");
    pulsar(&v, Key::End);
    reemplazar(&v, "Texto", "Creció en Tepoztlán con su abuela");
    oprimir(&v, "Guardar versión nueva");
    assert_eq!(
        (d.get_versiones().row_count(), d.get_leido().as_str()),
        (2, "Creció en Tepoztlán con su abuela")
    );
    ir(&v, "Versión (la más nueva primero)");
    pulsar(&v, Key::DownArrow);
    assert_eq!((d.get_version(), d.get_leido().as_str()), (1, "Creció en Tepoztlán"));
    recorrer(&v, "seccion-version-anterior");
    oprimir(&v, "Editar");
    assert_eq!(d.get_texto(), "Creció en Tepoztlán con su abuela", "se parte de la más nueva");
    reemplazar(&v, "Texto", "esto no");
    oprimir(&v, "Cancelar");
    assert_eq!((d.get_versiones().row_count(), d.get_version()), (2, 0));

    // Cambiar de pestaña guarda lo que se estaba escribiendo.
    oprimir(&v, "Medicación");
    assert_eq!((d.get_versiones().row_count(), d.get_leido().as_str()), (0, ""));
    oprimir(&v, "Editar");
    escribir(&v, "Sertralina 50 mg");
    oprimir(&v, "Contactos de emergencia");
    oprimir(&v, "Editar");
    escribir(&v, "Eulalia Contacto");
    oprimir(&v, "Siguiente sesión");
    oprimir(&v, "Medicación");
    assert_eq!((d.get_versiones().row_count(), d.get_leido().as_str()), (1, "Sertralina 50 mg"));

    // Diagnósticos, de los dos catálogos.
    oprimir(&v, "Diagnósticos");
    recorrer(&v, "diagnosticos-vacio");
    oprimir(&v, "Editar");
    teclear_en(&v, "Buscar por clave o nombre", "ansiedad");
    recorrer(&v, "diagnosticos-buscar");
    reemplazar(&v, "Buscar por clave o nombre", "6b00");
    oprimir(&v, "Resultados");
    oprimir(&v, "Resultados");
    assert_eq!(nombres(d.get_agregados()), ["6B00 Trastorno de ansiedad generalizada"], "una sola vez");
    ir(&v, "Catálogo");
    pulsar(&v, Key::DownArrow);
    assert_eq!((d.get_catalogo(), d.get_claves()), (1, 0));
    recorrer(&v, "cie10-sin-importar");
    let csv = c.de("kit").join("cie10.csv");
    std::fs::write(&csv, "clave,descripcion\nF41.1,Zozobra sintética\nF41.1,Otra\n").unwrap();
    app.importar_cie(&csv);
    dice("cie_linea", "");
    assert_eq!(d.get_numero(), 3);
    captura(&v, "cie10-error");
    std::fs::write(&csv, "clave,descripcion\nF41.1,Zozobra sintética\nF41.2,Otra\n").unwrap();
    app.importar_cie(&csv);
    dice("", "cie10");
    std::fs::remove_file(csv).unwrap();
    reemplazar(&v, "Buscar por clave o nombre", "sintetica");
    oprimir(&v, "Resultados");
    teclear_en(&v, "Texto", "Descartar hipotiroidismo");
    recorrer(&v, "diagnosticos-editar");
    ir(&v, "Texto");
    acciones.invoke_bloquear(); // guarda lo que se llevaba
    dice("", "");
    assert_eq!((d.get_texto().as_str(), d.get_agregados().row_count()), ("", 0));
    assert_eq!((d.get_de_quien().as_str(), d.get_ficha()), ("", Ficha::default()));
    app.abrir(CLAVE);
    acciones.invoke_expediente(individual.clone());
    oprimir(&v, "Diagnósticos");
    let leido =
        "6B00 Trastorno de ansiedad generalizada\nF41.1 Zozobra sintética\n\nDescartar hipotiroidismo";
    assert_eq!(d.get_leido(), leido);
    recorrer(&v, "diagnosticos");

    // Salir de una ficha con cambios pregunta, por donde se salga; sin cambios, no.
    let cerrar = || {
        v.window().dispatch_event(WindowEvent::CloseRequested);
        i_slint_backend_testing::mock_elapsed_time(Duration::from_millis(1)); // pasa un cuadro
    };
    acciones.invoke_paciente(doble.clone());
    oprimir(&v, "Editar datos");
    oprimir(&v, "Cancelar");
    assert_eq!(d.get_pantalla(), Pantalla::Ficha);
    oprimir(&v, "Editar datos");
    oprimir(&v, "Agenda");
    assert_eq!(d.get_pantalla(), Pantalla::Agenda);
    acciones.invoke_paciente(doble.clone());
    oprimir(&v, "Editar datos");
    reemplazar(&v, "Teléfono", "55 9999 0000");
    for salir in ["Agenda", "Pacientes", "Ajustes", "Bitácora", "Cancelar", "cerrar"] {
        if salir == "cerrar" {
            cerrar()
        } else {
            oprimir(&v, salir)
        }
        assert_eq!((d.get_pantalla(), d.get_descartar()), (Pantalla::Formulario, true), "{salir}");
        assert!(v.window().is_visible(), "{salir}");
        assert_eq!(enfocado(&v).as_deref(), Some("Seguir escribiendo"), "{salir}");
        pulsar(&v, Key::Return);
        assert_eq!(enfocado(&v).as_deref(), Some("Nombres"), "{salir}");
        assert_eq!((d.get_descartar(), d.get_borrador().telefono.as_str()), (false, "55 9999 0000"));
    }
    oprimir(&v, "Cancelar");
    recorrer(&v, "paciente-descartar");
    oprimir(&v, "Descartar cambios");
    assert_eq!((d.get_pantalla(), d.get_ficha().telefono.as_str()), (Pantalla::Ficha, ""));
    // Volver a como estaba no es un cambio.
    oprimir(&v, "Editar datos");
    teclear_en(&v, "Teléfono", "5");
    pulsar(&v, Key::Backspace);
    oprimir(&v, "Cancelar");
    assert_eq!(d.get_pantalla(), Pantalla::Ficha);
    // Uno nuevo, también al ir a ver a quien se le parece.
    acciones.invoke_ir(Pantalla::Pacientes);
    oprimir(&v, "Nuevo paciente");
    teclear_en(&v, "Nombres", "Eleuteria");
    teclear_en(&v, "Apellidos", "nunez farol");
    pulsar(&v, Key::Return);
    oprimir(&v, "Pacientes parecidos");
    assert!(d.get_descartar());
    oprimir(&v, "Seguir escribiendo");
    assert_eq!(enfocado(&v).as_deref(), Some("Corregir datos"));
    oprimir(&v, "Pacientes parecidos");
    oprimir(&v, "Descartar cambios");
    assert_eq!((d.get_pantalla(), d.get_paciente()), (Pantalla::Ficha, doble.clone()));
    // Al cerrar, descartar cierra.
    oprimir(&v, "Editar datos");
    reemplazar(&v, "Teléfono", "55 9999 0000");
    cerrar();
    oprimir(&v, "Descartar cambios");
    assert!(!v.window().is_visible());
    v.show().unwrap();
    v.window().dispatch_event(WindowEvent::WindowActiveChanged(true));

    // Bloquearse con la ficha a medias la pierde, y lo dice; sin cambios no hay nada que decir.
    acciones.invoke_paciente(doble.clone());
    oprimir(&v, "Editar datos");
    acciones.invoke_suspender();
    dice("", "suspension");
    app.abrir(CLAVE);
    acciones.invoke_paciente(doble.clone());
    oprimir(&v, "Editar datos");
    teclear_en(&v, "Teléfono", "55 9999 0000");
    acciones.invoke_suspender();
    dice("", "ficha_perdida");
    assert_eq!((d.get_borrador(), d.get_descartar()), (Ficha::default(), false));
    captura(&v, "acceso-ficha-perdida");
    app.abrir(CLAVE);

    // ARCO: pide confirmar, y ya no sale en la lista, la búsqueda, la agenda ni con su familia.
    let con_cita = {
        let mut sesion = app.sesion.borrow_mut();
        let s = sesion.as_mut().unwrap();
        let inicio = agenda::instante(s.lunes, 9, 0, &s.boveda.perfil().unwrap().zona());
        let cita = base::Cita { paciente: zoraida.to_string(), inicio, fin: inicio + 3000 };
        s.boveda.agendar(&cita).unwrap();
        move || d.get_citas().iter().any(|c| c.nombre == "Zoraida Ñúñez Farol")
    };
    let d = v.global::<Datos>();
    acciones.invoke_ir(Pantalla::Agenda);
    assert!(con_cita());
    acciones.invoke_paciente(zoraida.clone());
    oprimir(&v, "Bloquear (ARCO)");
    assert_eq!(enfocado(&v).as_deref(), Some("Motivo (queda cifrado)"));
    recorrer(&v, "ficha-arco");
    oprimir(&v, "Cancelar");
    oprimir(&v, "Bloquear (ARCO)");
    teclear_en(&v, "Motivo (queda cifrado)", "Carta notariada");
    oprimir(&v, "Sí, bloquear para siempre");
    assert_eq!((d.get_pantalla(), d.get_aviso().as_str()), (Pantalla::Pacientes, "bloqueado"));
    assert_eq!((d.get_total(), d.get_nombre().as_str()), (61, ""));
    for archivados in [false, true] {
        d.set_archivados(archivados);
        acciones.invoke_buscar("zoraida".into());
        assert_eq!(d.get_pacientes().row_count(), 0);
    }
    d.set_archivados(false);
    acciones.invoke_ir(Pantalla::Agenda);
    assert!(!con_cita());
    acciones.invoke_expediente(individual);
    assert_eq!((d.get_error().as_str(), d.get_pantalla()), ("no_esta", Pantalla::Agenda));
    acciones.invoke_paciente(doble);
    assert_eq!((d.get_nombre().as_str(), d.get_expedientes().row_count()), ("Eleuteria nunez farol", 0));

    let secretos = [
        "Zoraida",
        "Eleuteria",
        "ñez Farol",
        "1234 5678",
        "zoraida@",
        "GODE561231",
        "sala-zoraida",
        "Calle Inventada",
        "31/12/1956",
        "1956-12-31",
        "9999 0000",
        "Tepoztl",
        "Sertralina",
        "Eulalia",
        "6B00",
        "ansiedad",
        "Zozobra",
        "hipotiroidismo",
        "notariada",
    ];
    nada_legible(&[c.de("datos")], &secretos);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Con el código sin optimizar: en el programa de verdad tarda bastante menos.
#[test]
fn cinco_mil_pacientes_en_la_ventana() {
    plataforma();
    let c = Carpetas::nuevas("cinco-mil");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    app.con(|_, s| ejemplo::cargar(&s.boveda, 5000));
    acciones.invoke_bloquear();
    app.abrir(CLAVE);
    acciones.invoke_ir(Pantalla::Agenda);
    let dibujar = || v.window().take_snapshot().unwrap();
    let mide = |que: &str, hacer: &dyn Fn()| {
        let antes = Instant::now();
        hacer();
        dibujar();
        let tardo = antes.elapsed();
        println!("5,000 pacientes, {que}: {tardo:?}");
        assert!(tardo < Duration::from_secs(1), "{que}: {tardo:?}");
    };
    // Lo que se lee del disco al entrar, y lo que tarda la pantalla.
    mide("leerlos y abrir la lista", &|| {
        app.con(|_, s| {
            s.pacientes = s.boveda.pacientes()?;
            Ok(())
        });
        acciones.invoke_ir(Pantalla::Pacientes);
    });
    assert_eq!(d.get_pacientes().row_count(), 5000);
    ir(&v, "Buscar por nombre, teléfono o CURP");
    mide("buscar, una letra", &|| escribir(&v, "z"));
    mide("buscar, el resto", &|| escribir(&v, "oe ejemplo"));
    assert!((1..5000).contains(&d.get_pacientes().row_count()));
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

#[test]
fn una_carpeta_regresada_se_ve_en_la_bitacora() {
    plataforma();
    let c = Carpetas::nuevas("regresada");
    let llavero = Mentira::default();
    let (v, app) = abrir_con_llavero(c.de("datos"), &llavero);
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let copiar = |de: &str, a: &str| {
        let _ = std::fs::remove_dir_all(c.de(a));
        std::fs::create_dir(c.de(a)).unwrap();
        for archivo in std::fs::read_dir(c.de(de)).unwrap() {
            let archivo = archivo.unwrap();
            std::fs::copy(archivo.path(), c.de(a).join(archivo.file_name())).unwrap();
        }
    };
    let verificar = |pantalla: &str| {
        acciones.invoke_ir(Pantalla::Bitacora);
        oprimir(&v, "Verificar");
        // Otra vez, para que lo que se anotó salga en la lista.
        let (estado, numero) = (d.get_bitacora_estado(), d.get_bitacora_numero());
        acciones.invoke_ir(Pantalla::Bitacora);
        d.set_bitacora_estado(estado.clone());
        d.set_bitacora_numero(numero);
        recorrer(&v, pantalla);
        assert_eq!(d.get_error(), "");
        estado.to_string()
    };
    let hay = |accion: &str| d.get_sucesos().iter().any(|s| s.accion == accion);
    let apunte = || llavero.0.borrow().values().next().cloned();

    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    acciones.invoke_ejemplo();
    assert_eq!(verificar("bitacora-integra"), "integra");
    assert!(!hay("bitacora.sin_testigo"), "una cuenta nueva no echa de menos nada");
    // Se renueva al verificar, al bloquear, al respaldar y al cerrar.
    let cambia = |momento: &str, hacer: &dyn Fn()| {
        let antes = apunte();
        hacer();
        assert!(apunte().is_some() && apunte() != antes, "{momento}");
    };
    cambia("verificar", &|| app.verificar());
    app.con_carpeta(c.de("usb").to_str().unwrap());
    cambia("respaldar", &|| app.respaldar());
    cambia("bloquear", &|| acciones.invoke_bloquear());
    copiar("datos", "vieja");
    cambia("entrar", &|| app.abrir(CLAVE));
    acciones.invoke_ir(Pantalla::Bitacora);
    cambia("cerrar", &|| app.despedirse());

    // Regresaron la carpeta y además borraron lo apuntado: no se acusa a nadie, y se dice.
    copiar("vieja", "datos");
    llavero.0.borrow_mut().clear();
    app.abrir(CLAVE);
    assert_eq!((d.get_pantalla(), d.get_error().as_str()), (Pantalla::Pacientes, ""));
    assert_eq!(verificar("bitacora-sin-testigo"), "sin_testigo");
    assert!(hay("bitacora.sin_testigo") && !hay("bitacora.cortada"));
    app.despedirse();

    // Solo regresaron la carpeta: se puede entrar, y se dice.
    copiar("vieja", "datos");
    app.abrir(CLAVE);
    assert_eq!((d.get_pantalla(), d.get_error().as_str()), (Pantalla::Pacientes, ""));
    assert_eq!(verificar("bitacora-cortada"), "cortada");
    assert!(hay("bitacora.cortada"));
    d.set_bitacora_estado("alterada".into());
    recorrer(&v, "bitacora-alterada");

    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Los textos que van a `@tr(…)` y los que tienen traducción son los mismos, y ninguna está vacía.
#[test]
fn no_falta_ninguna_traduccion() {
    let ui = [
        include_str!("../ui/acceso.slint"),
        include_str!("../ui/ajustes.slint"),
        include_str!("../ui/bitacora.slint"),
        include_str!("../ui/datos.slint"),
        include_str!("../ui/editor.slint"),
        include_str!("../ui/expediente.slint"),
        include_str!("../ui/pacientes.slint"),
        include_str!("../ui/piezas.slint"),
        include_str!("../ui/principal.slint"),
        include_str!("../ui/textos.slint"),
    ];
    let archivos = std::fs::read_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/ui")).unwrap();
    let archivos = archivos.filter(|a| a.as_ref().unwrap().path().extension().is_some_and(|e| e == "slint"));
    assert_eq!(archivos.count(), ui.len(), "hay un archivo de ui/ que esta prueba no lee");
    let entre_comillas = |t: &str| t.split_once('"').unwrap().1.split_once('"').unwrap().0.to_owned();
    let usados: BTreeSet<String> =
        ui.iter().flat_map(|u| u.split("@tr(").skip(1)).map(entre_comillas).collect();

    let po = include_str!("../traducciones/en/LC_MESSAGES/monali-lite.po").replace("\r\n", "\n");
    let mut traducidos = BTreeSet::new();
    for entrada in po.split("\n\n").skip(1) {
        for renglon in entrada.lines() {
            assert!(!entre_comillas(renglon).is_empty(), "sin traducir: {entrada}");
        }
        assert!(traducidos.insert(entre_comillas(entrada)), "repetida: {entrada}");
    }
    assert_eq!(usados.difference(&traducidos).collect::<Vec<_>>(), Vec::<&String>::new(), "sin traducir");
    assert_eq!(traducidos.difference(&usados).collect::<Vec<_>>(), Vec::<&String>::new(), "ya no se usan");
}

/// Cada código que puede salir del núcleo tiene su texto.
#[test]
fn cada_codigo_tiene_su_texto() {
    let textos = include_str!("../ui/textos.slint");
    let bitacora = include_str!("../../nucleo/src/bitacora.rs");
    let acciones: Vec<&str> = bitacora
        .split('"')
        .filter(|t| {
            GRUPOS.iter().any(|g| {
                !g.is_empty()
                    && t.strip_prefix(g).is_some_and(|r| r.starts_with('.'))
                    && !t.ends_with("sqlite3")
            })
        })
        .collect();
    assert!(acciones.len() >= 34, "{acciones:?}");
    let errores = include_str!("../../nucleo/src/lib.rs").split("=> \"").skip(1);
    let errores: Vec<&str> = errores.map(|t| t.split_once('"').unwrap().0).collect();
    assert!(errores.len() >= 19, "{errores:?}");
    // Los de `Dato` no pasan por ahí: su código es el que se escribió donde se revisa.
    let nucleo = std::fs::read_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../nucleo/src")).unwrap();
    let mut de_dato = BTreeSet::new();
    for archivo in nucleo
        .map(|a| a.unwrap().path())
        .chain([PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../nucleo/src/pais/mx.rs"))])
    {
        let codigo = std::fs::read_to_string(archivo).unwrap_or_default();
        let codigo = codigo.split("#[cfg(test)]").next().unwrap();
        // Los de una plantilla se escriben con el campo que falla.
        let de_plantilla = codigo.split('"').filter(|t| {
            let letras = |c: char| c.is_ascii_lowercase() || c == '_';
            ["_texto", "_vacia", "_repetida", "_rango", "_alerta", "_invalida"].iter().any(|f| t.ends_with(f))
                && t.starts_with("plantilla_")
                && t.chars().all(letras)
        });
        de_dato.extend(de_plantilla.map(str::to_owned));
        de_dato.extend(codigo.split("Dato(\"").skip(1).map(|t| t.split_once('"').unwrap().0.to_owned()));
    }
    assert!(de_dato.len() >= 10, "{de_dato:?}");
    for codigo in &de_dato {
        assert!(textos.contains(&format!("codigo == \"{codigo}\"")), "falta el texto de {codigo}");
    }
    // `sin_cuenta` y `contenido` no llegan a la ventana: hoy no hay desde dónde provocarlos.
    let llegan = errores.into_iter().filter(|e| !["sin_cuenta", "contenido"].contains(e));
    for codigo in acciones.into_iter().chain(llegan) {
        assert!(textos.contains(&format!("codigo == \"{codigo}\"")), "falta el texto de {codigo}");
    }
}
