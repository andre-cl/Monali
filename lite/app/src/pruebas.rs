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
use monali_nucleo::citas::Pedido;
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

/// Lo que no se deshace pregunta con el foco en «Seguir escribiendo»: un Intro de más cierra la pregunta y no
/// hace nada. La captura es de cómo se abre, antes de mover el foco.
fn pregunta_sin_peligro(v: &Ventana, boton: &str, cual: Confirmar, pantalla: &str) {
    let d = v.global::<Datos>();
    let antes = || (d.get_vista_notas(), d.get_nota_estado(), d.get_notas().row_count(), d.get_escrito());
    let como_estaba = antes();
    oprimir(v, boton);
    assert_eq!((d.get_confirmar(), enfocado(v).as_deref()), (cual, Some("Seguir escribiendo")));
    captura(v, pantalla);
    pulsar(v, Key::Return);
    assert_eq!(d.get_confirmar(), Confirmar::Nada, "{pantalla}");
    assert_eq!(antes(), como_estaba, "{pantalla}");
    assert!(d.get_error().is_empty() && d.get_aviso().is_empty(), "{pantalla}");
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

/// Un borrador con la primera plantilla y este texto en su primer campo, sin pasar por la ventana.
pub fn poner_nota(app: &App, expediente: &str, texto: &str) {
    assert!(app.con(|_, s| {
        let v = s.boveda.plantilla_por_defecto()?;
        let campos = serde_json::Map::from_iter([(v.plantilla.campos[0].id.clone(), texto.into())]);
        let (plantilla, version) = (v.uid.as_str(), v.numero);
        let nota =
            monali_nucleo::notas::Borrador { uid: None, expediente, plantilla, version, campos: &campos };
        s.boveda.guardar_nota(&nota).map(drop)
    }));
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
        acciones.invoke_nueva_nota();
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
    let reciente = |d: &Datos<'_>| d.get_notas().row_data(0).unwrap();
    acciones.invoke_expediente(expediente.clone());
    assert!(reciente(&d).nombre.ends_with(NOTA));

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
    poner_nota(&app, &expediente, NOTA);
    app.despedirse();
    assert_eq!(en_usb().len(), 2, "al cerrar, si algo cambió");
    app.abrir(CLAVE);
    app.despedirse();
    assert_eq!(en_usb().len(), 2, "sin cambios no hace falta otro");

    // Sin la carpeta, cierra igual y lo dice al volver.
    let guardados = en_usb();
    std::fs::rename(c.de("usb"), c.de("lejos")).unwrap();
    app.abrir(CLAVE);
    poner_nota(&app, &expediente, "otra cosa");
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
    assert!(d2.get_notas().iter().any(|n| n.nombre.ends_with(NOTA)));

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

fn copiar(de: &Path, a: &Path) {
    let _ = std::fs::remove_dir_all(a);
    std::fs::create_dir(a).unwrap();
    for archivo in std::fs::read_dir(de).unwrap() {
        let archivo = archivo.unwrap();
        std::fs::copy(archivo.path(), a.join(archivo.file_name())).unwrap();
    }
}

/// Deja correr el reloj de la ventana, como cuando alguien se queda viéndola.
fn pasan(segundos: u64) {
    (0..segundos * 4).for_each(|_| i_slint_backend_testing::mock_elapsed_time(Duration::from_millis(250)));
}

/// Un paciente con su expediente abierto, y el uid del expediente.
fn con_expediente(app: &App) -> String {
    let mut uid = String::new();
    app.con(|_, s| {
        let p = Paciente { nombres: "Zoraida".into(), apellidos: "Farol".into(), ..Default::default() };
        let p = s.boveda.guardar_paciente(&p)?;
        uid = s.boveda.nuevo_expediente(&[&p.uid])?;
        s.pacientes = s.boveda.pacientes()?;
        Ok(())
    });
    uid
}

#[test]
fn una_nota_del_borrador_a_los_anexos_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("notas");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let dice = |error: &str, aviso: &str| {
        assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), (error, aviso));
    };
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    let expediente = con_expediente(&app);

    // Una plantilla propia, con todos los tipos de campo.
    oprimir(&v, "Plantillas");
    recorrer(&v, "plantillas");
    oprimir(&v, "Nueva plantilla");
    assert_eq!(enfocado(&v).as_deref(), Some("Nombre de la plantilla"));
    oprimir(&v, "Guardar plantilla");
    dice("plantilla_texto", "");
    teclear_en(&v, "Nombre de la plantilla", "Bitácora onírica");
    let campos = [
        ("Relato", 0),
        ("Apodo", 1),
        ("Intensidad", 2),
        ("Riesgo", 3),
        ("Ambiente", 4),
        ("Ocurrió", 5),
        ("Horas", 6),
    ];
    for (i, (nombre, tipo)) in campos.into_iter().enumerate() {
        if i > 0 {
            oprimir(&v, "Agregar campo");
            pasan(1);
            assert_eq!(enfocado(&v).as_deref(), Some("Nombre del campo"));
        }
        teclear_en(&v, "Nombre del campo", nombre);
        ir(&v, "Tipo");
        (0..tipo).for_each(|_| pulsar(&v, Key::DownArrow));
        match nombre {
            "Relato" => {
                ir(&v, "Obligatorio");
                pulsar(&v, " ");
            }
            "Intensidad" => {
                assert_eq!((d.get_molde().min.as_str(), d.get_molde().max.as_str()), ("0", "10"));
                teclear_en(&v, "Alerta desde", "ocho");
                recorrer(&v, "plantilla-escala");
                oprimir(&v, "Guardar plantilla");
                assert_eq!((d.get_error().as_str(), d.get_numero()), ("plantilla_numero", 3));
                recorrer(&v, "plantilla-error");
                reemplazar(&v, "Alerta desde", "8");
            }
            "Riesgo" => {
                ir(&v, "Alerta si se contesta");
                pulsar(&v, Key::DownArrow);
            }
            "Ambiente" => {
                teclear_en(&v, "Opciones, una por renglón", "Sereno");
                pulsar(&v, Key::Return);
                escribir(&v, "Tormenta");
                ir(&v, "Alerta si se contesta");
                (0..2).for_each(|_| pulsar(&v, Key::DownArrow));
                recorrer(&v, "plantilla-opciones");
            }
            _ => {}
        }
    }
    // Salir pregunta; quedarse no pierde nada.
    oprimir(&v, "Cancelar");
    assert!(d.get_descartar());
    recorrer(&v, "plantilla-descartar");
    oprimir(&v, "Seguir escribiendo");
    oprimir(&v, "Guardar plantilla");
    dice("", "plantilla");
    recorrer(&v, "plantilla-propia");
    for esperado in ["Bitácora", "Obligatorio", "0–10", "Alerta: ≥ 8", "Alerta: Sí", "Alerta: Tormenta"]
    {
        let todo = format!("{} {}", d.get_plantilla_nombre(), d.get_escrito());
        assert!(todo.contains(esperado), "{esperado}: {todo}");
    }
    oprimir(&v, "Usar en las notas nuevas");
    dice("", "plantilla_defecto");

    // La nota: cada tipo de campo, con el teclado.
    acciones.invoke_expediente(expediente.as_str().into());
    recorrer(&v, "notas-vacia");
    oprimir(&v, "Nueva nota");
    assert_eq!(enfocado(&v).as_deref(), Some("Relato"));
    recorrer(&v, "nota-nueva");
    oprimir(&v, "Firmar");
    dice("nota_campo", "");
    recorrer(&v, "nota-falta");
    ir(&v, "Relato");
    escribir(&v, "Voló sobre un archipi");
    v.window().dispatch_event(WindowEvent::KeyPressed { text: Key::Control.into() });
    pulsar(&v, "b");
    v.window().dispatch_event(WindowEvent::KeyReleased { text: Key::Control.into() });
    escribir(&v, "élago");
    recorrer(&v, "nota-formato");
    oprimir(&v, "Siguiente");
    pasan(1);
    assert_eq!(enfocado(&v).as_deref(), Some("Apodo"));
    escribir(&v, "Vuelo *raro*");
    pulsar(&v, Key::Return); // Intro pasa al siguiente
    pasan(1);
    assert_eq!(enfocado(&v).as_deref(), Some("Intensidad (0–10)"));
    escribir(&v, "99");
    assert!(d.get_malo());
    recorrer(&v, "nota-valor-malo");
    // No deja salir ni firmar con un valor que no se puede guardar.
    for salir in ["Volver a las notas", "Agenda", "Firmar"] {
        oprimir(&v, salir);
        dice("campo_malo", "");
        assert_eq!((d.get_vista_notas(), d.get_campo()), (VistaNotas::Escribir, 2), "{salir}");
        pasan(4); // el guardado automático no quita el aviso
        dice("campo_malo", "");
    }
    reemplazar(&v, "Intensidad (0–10)", "9");
    assert!(!d.get_malo() && d.get_con_alerta());
    recorrer(&v, "nota-alerta");
    ir(&v, "Campos de la nota (* obligatorio)");
    pulsar(&v, Key::DownArrow);
    pulsar(&v, Key::Return);
    pasan(1);
    assert_eq!(enfocado(&v).as_deref(), Some("Riesgo"));
    (0..2).for_each(|_| pulsar(&v, Key::DownArrow));
    assert!(!d.get_con_alerta());
    oprimir(&v, "Siguiente");
    pasan(1);
    assert_eq!((enfocado(&v).as_deref(), d.get_opcion()), (Some("Ambiente"), 0));
    (0..2).for_each(|_| pulsar(&v, Key::DownArrow));
    assert!(d.get_con_alerta());
    recorrer(&v, "nota-opciones");
    oprimir(&v, "Siguiente");
    teclear_en(&v, "Ocurrió (día/mes/año)", "28/02/2026");
    oprimir(&v, "Siguiente");
    teclear_en(&v, "Horas", "4.5");
    oprimir(&v, "Anterior");
    assert_eq!(d.get_respuesta(), "28/02/2026");
    // Volver no pierde nada, ni el formato.
    oprimir(&v, "Volver a las notas");
    let fila = d.get_notas().row_data(0).unwrap();
    assert_eq!((fila.numero, fila.alerta), (0, true));
    assert!(fila.nombre.ends_with("Bitácora onírica · Voló sobre un archipiélago"), "{}", fila.nombre);
    assert_eq!(d.get_alerta_de(), "", "solo cuenta lo firmado");
    recorrer(&v, "notas-borrador");
    oprimir(&v, "Notas, la más nueva primero");
    assert_eq!(d.get_nota(), "Voló sobre un archipi**élago**");

    // Cambiar la plantilla avisa antes de borrar, y se puede cancelar en los dos pasos.
    pregunta_sin_peligro(&v, "Cambiar plantilla", Confirmar::Cambiar, "nota-cambiar-plantilla-al-abrir");
    oprimir(&v, "Cambiar plantilla");
    assert_eq!(enfocado(&v).as_deref(), Some("Seguir escribiendo"));
    recorrer(&v, "nota-cambiar-plantilla");
    oprimir(&v, "Elegir otra");
    recorrer(&v, "nota-elegir-plantilla");
    oprimir(&v, "Cancelar");
    assert_eq!(
        (d.get_vista_notas(), d.get_escrito().as_str()),
        (VistaNotas::Escribir, "Voló sobre un archipiélago")
    );

    // Firmar explica, pide confirmar y ya no deja cambiar nada.
    pregunta_sin_peligro(&v, "Firmar", Confirmar::Firmar, "nota-firmar-al-abrir");
    oprimir(&v, "Firmar");
    assert_eq!((d.get_confirmar(), enfocado(&v).as_deref()), (Confirmar::Firmar, Some("Seguir escribiendo")));
    recorrer(&v, "nota-firmar");
    oprimir(&v, "Seguir escribiendo");
    oprimir(&v, "Firmar");
    oprimir(&v, "Sí, firmar");
    dice("", "firmada");
    assert_eq!((d.get_vista_notas(), d.get_nota_estado()), (VistaNotas::Leer, 1));
    recorrer(&v, "nota-firmada");
    let leida = d.get_escrito();
    for esperado in [
        "Voló sobre un archipiélago",
        "Vuelo *raro*",
        "9 / 10 (Alerta)",
        "Tormenta (Alerta)",
        "28/02/2026",
        "4.5",
    ] {
        assert!(leida.contains(esperado), "{esperado}: {leida}");
    }
    ir(&v, "Contenido de la nota");
    escribir(&v, "zz");
    pulsar(&v, Key::Backspace);
    pulsar(&v, Key::Return);
    acciones.invoke_formato("negritas".into());
    assert!(!acciones.invoke_tecla("b".into(), false, true));
    acciones.invoke_escrito("otra cosa".into(), 0);
    assert_eq!((d.get_escrito(), d.get_guardado()), (leida.clone(), true));
    assert!(app.pdf_de_la_nota().unwrap().starts_with(b"%PDF"));

    // El anexo: se aparta mientras se escribe, y después tampoco cambia.
    oprimir(&v, "Escribir un anexo");
    assert_eq!(enfocado(&v).as_deref(), Some("Anexo nuevo"));
    oprimir(&v, "Agregar anexo");
    dice("anexo_vacio", "");
    teclear_en(&v, "Anexo nuevo", "Faltó decir que había un faro");
    recorrer(&v, "nota-anexo");
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Notas, la más nueva primero");
    dice("", "recuperado");
    assert_eq!(d.get_anexo(), "Faltó decir que había un faro");
    oprimir(&v, "Agregar anexo");
    dice("", "anexo");
    assert!(d.get_escrito().contains("Faltó decir que había un faro"));
    recorrer(&v, "nota-con-anexo");
    oprimir(&v, "Escribir un anexo");
    escribir(&v, "esto no");
    oprimir(&v, "Cancelar");
    oprimir(&v, "Volver a las notas");
    let fila = d.get_notas().row_data(0).unwrap();
    assert_eq!((fila.numero, fila.alerta), (1 + 4, true));
    assert_eq!(d.get_alerta_de(), "Intensidad, Ambiente");

    // Una versión nueva de la plantilla no cambia la nota firmada.
    oprimir(&v, "Plantillas");
    ir(&v, "Plantillas");
    let lugar = d.get_plantillas().iter().position(|p| p.nombre == "Bitácora onírica").unwrap();
    acciones.invoke_abrir_plantilla(d.get_plantillas().row_data(lugar).unwrap().uid);
    oprimir(&v, "Editar");
    reemplazar(&v, "Nombre de la plantilla", "Bitácora nueva");
    oprimir(&v, "Quitar campo");
    oprimir(&v, "Bajar");
    oprimir(&v, "Guardar plantilla");
    dice("", "plantilla");
    assert_eq!((d.get_plantilla_version(), d.get_plantilla_defecto()), (2, true));
    assert!(d.get_escrito().starts_with("Intensidad"));
    oprimir(&v, "Editar");
    oprimir(&v, "Guardar plantilla");
    dice("", "sin_cambios");
    oprimir(&v, "Archivar");
    dice("", "plantilla_archivada");
    recorrer(&v, "plantilla-archivada");
    oprimir(&v, "Volver a usar");
    dice("", "plantilla_activa");
    // Una incluida solo se copia.
    acciones.invoke_ir(Pantalla::Plantillas);
    let soap = d.get_plantillas().iter().find(|p| p.nombre == "SOAP").unwrap();
    acciones.invoke_abrir_plantilla(soap.uid);
    recorrer(&v, "plantilla-incluida");
    oprimir(&v, "Hacer una copia");
    assert_eq!(d.get_plantilla_nombre(), "SOAP (copia)");
    oprimir(&v, "Guardar plantilla");
    dice("", "plantilla");
    assert!(d.get_plantilla_propia() && d.get_escrito().contains("Riesgo suicida"));

    acciones.invoke_expediente(expediente.as_str().into());
    recorrer(&v, "notas-firmada");
    oprimir(&v, "Notas, la más nueva primero");
    assert_eq!(d.get_nota_titulo(), "Bitácora onírica");
    assert!(d.get_escrito().starts_with("Relato\nVoló"), "{}", d.get_escrito());

    // Descartar pide confirmar.
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Nueva nota");
    escribir(&v, "9");
    pregunta_sin_peligro(&v, "Descartar", Confirmar::Descartar, "nota-descartar-al-abrir");
    oprimir(&v, "Descartar");
    recorrer(&v, "nota-descartar");
    oprimir(&v, "Seguir escribiendo");
    assert_eq!(d.get_respuesta(), "9");
    oprimir(&v, "Volver a las notas");
    assert_eq!(d.get_notas().row_count(), 2);
    oprimir(&v, "Notas, la más nueva primero");
    oprimir(&v, "Descartar");
    oprimir(&v, "Sí, descartar");
    dice("", "descartada");
    assert_eq!(d.get_notas().row_count(), 1);
    // Abrir una nueva y no escribir nada no deja una nota vacía.
    oprimir(&v, "Nueva nota");
    oprimir(&v, "Volver a las notas");
    assert_eq!(d.get_notas().row_count(), 1);

    // Los otros dos estados de una firma se distinguen a la vista.
    oprimir(&v, "Notas, la más nueva primero");
    for estado in [2, 3] {
        d.set_nota_estado(estado);
        recorrer(&v, &format!("nota-estado-{estado}"));
    }
    // Un borrador que no abre también se descarta desde aquí, con la misma pregunta.
    d.set_nota_estado(0);
    pregunta_sin_peligro(&v, "Descartar", Confirmar::Descartar, "nota-leer-descartar-al-abrir");

    // La ficha dice que hay una alerta, y bloquear no deja nada en la ventana.
    acciones.invoke_ir(Pantalla::Pacientes);
    acciones.invoke_paciente(d.get_pacientes().row_data(0).unwrap().uid);
    assert!(d.get_expedientes().row_data(0).unwrap().alerta);
    recorrer(&v, "ficha-con-alerta");
    oprimir(&v, "Expedientes");
    oprimir(&v, "Nueva nota");
    escribir(&v, "nueve");
    acciones.invoke_bloquear();
    dice("", "campo_perdido");
    for texto in [d.get_escrito(), d.get_nota(), d.get_respuesta(), d.get_nota_titulo(), d.get_alerta_de()] {
        assert_eq!(texto, "");
    }
    for filas in [d.get_notas(), d.get_campos(), d.get_plantillas()] {
        assert_eq!(filas.row_count(), 0);
    }
    let secretos =
        ["Bitácora", "onírica", "Relato", "archipi", "Vuelo", "Tormenta", "2026-02-28", "28/02", "un faro"];
    nada_legible(&[c.de("datos")], &secretos);
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Los diálogos del sistema no se prueban: `adjuntar` y `copiar` reciben lo que la persona elige en ellos.
#[test]
fn adjuntos_y_tareas_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("adjuntos");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let dice = |error: &str, aviso: &str| {
        assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), (error, aviso));
    };
    let archivo = |nombre: &str, datos: &str| {
        let ruta = c.0.join(nombre);
        std::fs::write(&ruta, datos).unwrap();
        ruta
    };
    let estudio = |nombre: &str| archivo(nombre, &format!("%PDF-1.7 {nombre} parsimonioso"));
    const LISTA: &str = "Adjuntos, del más viejo al más nuevo";
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    let expediente = con_expediente(&app);
    app.con(|_, s| {
        let plantillas = s.boveda.plantillas()?;
        s.boveda.usar_por_defecto(&plantillas.iter().find(|p| p.plantilla.clave == "narrativa").unwrap().uid)
    });
    acciones.invoke_expediente(expediente.as_str().into());

    // En el expediente: lo que no se admite se dice y no deja nada.
    oprimir(&v, "Adjuntos");
    assert!(d.get_puede_adjuntar());
    recorrer(&v, "adjuntos-vacio");
    app.adjuntar(&archivo("programa.pdf", "MZ"));
    dice("tipo_no_permitido", "");
    app.adjuntar(&archivo("foto.png", "%PDF-"));
    dice("extension_no_coincide", "");
    recorrer(&v, "adjuntos-error");
    app.adjuntar(&archivo("vacio.pdf", ""));
    dice("adjunto_vacio", "");
    let grande = archivo("grande.pdf", "%PDF-");
    std::fs::File::options().write(true).open(&grande).unwrap().set_len((10 << 20) + 1).unwrap();
    app.adjuntar(&grande);
    dice("adjunto_grande", "");
    app.adjuntar(&c.0.join("no está.pdf"));
    dice("archivo", "");
    assert_eq!(d.get_adjuntos().row_count(), 0);
    app.adjuntar(&estudio("Electroencefalograma.pdf"));
    dice("", "adjunto");
    app.adjuntar(&estudio(&format!("Un nombre {}largo.pdf", "muy, muy ".repeat(12))));

    // Una copia: primero avisa que queda sin cifrar.
    oprimir(&v, LISTA);
    assert_eq!(enfocado(&v).as_deref(), Some("Guardar una copia sin cifrar"));
    recorrer(&v, "adjunto");
    let abierto = app.abrir_adjunto().unwrap();
    assert_eq!(abierto.nombre, "Electroencefalograma.pdf");
    app.copiar(&abierto, &c.0.join("no hay/copia.pdf"));
    dice("archivo", "");
    let copia = c.0.join("copia.pdf");
    app.copiar(&abierto, &copia);
    dice("", "copia");
    assert_eq!(std::fs::read_to_string(&copia).unwrap(), "%PDF-1.7 Electroencefalograma.pdf parsimonioso");
    // Archivar pregunta, con el foco en no hacerlo.
    oprimir(&v, "Archivar");
    assert_eq!((d.get_confirmar(), enfocado(&v).as_deref()), (Confirmar::Quitar, Some("Cancelar")));
    captura(&v, "adjunto-archivar-al-abrir");
    pulsar(&v, Key::Return);
    assert_eq!((d.get_confirmar(), d.get_adjuntos().row_data(0).unwrap().numero), (Confirmar::Nada, 8));
    oprimir(&v, "Archivar");
    recorrer(&v, "adjunto-archivar");
    oprimir(&v, "Sí, archivar");
    dice("", "adjunto_archivado");
    assert_eq!(d.get_adjuntos().row_data(0).unwrap().numero, 4);
    recorrer(&v, "adjuntos");
    oprimir(&v, LISTA);
    assert!(!controles(&v, "archivado").contains("Archivar"));
    assert!(app.abrir_adjunto().is_some());
    oprimir(&v, "Volver a la lista");
    assert_eq!(enfocado(&v).as_deref(), Some(LISTA));

    // En una nota nueva: agregarle uno la guarda; un archivo que no se admite, no.
    oprimir(&v, "Notas");
    oprimir(&v, "Nueva nota");
    oprimir(&v, "Adjuntos");
    assert_eq!(d.get_vista_notas(), VistaNotas::Adjuntos);
    app.adjuntar(&archivo("programa.pdf", "MZ"));
    oprimir(&v, "Volver a las notas");
    assert_eq!(d.get_notas().row_count(), 0);
    oprimir(&v, "Nueva nota");
    escribir(&v, "Trajo un estudio");
    oprimir(&v, "Adjuntos");
    recorrer(&v, "nota-adjuntos-vacio");
    app.adjuntar(&estudio("Polisomnografía.pdf"));
    app.adjuntar(&estudio("Equivocado.pdf"));
    dice("", "adjunto");
    recorrer(&v, "nota-adjuntos");
    ir(&v, LISTA);
    pulsar(&v, Key::DownArrow);
    pulsar(&v, Key::Return);
    oprimir(&v, "Quitar");
    recorrer(&v, "nota-adjunto-quitar");
    oprimir(&v, "Cancelar");
    oprimir(&v, "Quitar");
    oprimir(&v, "Sí, quitar");
    dice("", "adjunto_quitado");
    assert_eq!(nombres(d.get_adjuntos()), ["Polisomnografía.pdf"]);
    oprimir(&v, "Volver a la nota");
    assert_eq!((d.get_vista_notas(), d.get_escrito().as_str()), (VistaNotas::Escribir, "Trajo un estudio"));
    recorrer(&v, "nota-con-adjuntos");
    // Desde la pestaña se ven los de las notas, pero no se archivan.
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Adjuntos");
    let numeros: Vec<i32> = d.get_adjuntos().iter().map(|f| f.numero).collect();
    assert_eq!(numeros, [4, 8, 1]);
    oprimir(&v, "Notas");
    oprimir(&v, "Notas, la más nueva primero");
    assert_eq!(d.get_adjuntos_nota(), 1);

    // Firmada: se ven y se copian, nada más.
    oprimir(&v, "Siguiente");
    pulsar(&v, Key::DownArrow);
    oprimir(&v, "Firmar");
    oprimir(&v, "Sí, firmar");
    dice("", "firmada");
    assert_eq!(d.get_nota_estado(), 1);
    recorrer(&v, "nota-firmada-con-adjuntos");
    oprimir(&v, "Adjuntos (1)");
    assert!(!d.get_puede_adjuntar());
    recorrer(&v, "nota-firmada-adjuntos");
    oprimir(&v, LISTA);
    assert!(!controles(&v, "firmado").contains("Quitar"));
    assert!(app.abrir_adjunto().is_some());
    oprimir(&v, "Volver a la lista");
    oprimir(&v, "Volver a la nota");

    // El anexo lleva los suyos desde antes de agregarse, y no se pierden al salir.
    oprimir(&v, "Escribir un anexo");
    escribir(&v, "Llegó la carta");
    recorrer(&v, "nota-firmada-anexo");
    oprimir(&v, "Adjuntos");
    app.adjuntar(&estudio("Carta escolar.pdf"));
    dice("", "adjunto");
    recorrer(&v, "anexo-adjuntos");
    oprimir(&v, "Volver a la nota");
    assert_eq!((d.get_anexo().as_str(), d.get_adjuntos_anexo()), ("Llegó la carta", 1));
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Notas, la más nueva primero");
    dice("", "recuperado");
    recorrer(&v, "nota-anexo-con-adjuntos");
    pregunta_sin_peligro_con_aviso(&v);
    oprimir(&v, "Agregar anexo");
    dice("", "anexo");
    assert_eq!((d.get_nota_estado(), d.get_adjuntos_nota(), d.get_anexando()), (1, 2, false));
    // Cancelar otro se lleva sus adjuntos.
    oprimir(&v, "Escribir un anexo");
    oprimir(&v, "Adjuntos");
    app.adjuntar(&estudio("Trámite.pdf"));
    oprimir(&v, "Volver a la nota");
    oprimir(&v, "Cancelar");
    recorrer(&v, "anexo-descartar");
    oprimir(&v, "Sí, descartar");
    assert_eq!((d.get_anexando(), d.get_confirmar()), (false, Confirmar::Nada));
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Adjuntos");
    assert_eq!(d.get_adjuntos().row_count(), 4);

    // Las tareas.
    oprimir(&v, "Tareas");
    assert_eq!(enfocado(&v).as_deref(), Some("Tarea nueva: qué hay que hacer"));
    recorrer(&v, "tareas-vacia");
    oprimir(&v, "Agregar tarea");
    dice("tarea_vacia", "");
    teclear_en(&v, "Tarea nueva: qué hay que hacer", "Registro de sueño");
    teclear_en(&v, "Fecha límite (día/mes/año)", "31/02/2026");
    oprimir(&v, "Agregar tarea");
    dice("fecha", "");
    reemplazar(&v, "Fecha límite (día/mes/año)", "28/02/2020");
    pulsar(&v, Key::Return);
    dice("", "tarea");
    assert!(d.get_tarea_nueva().is_empty() && d.get_tarea_fecha().is_empty());
    teclear_en(&v, "Tarea nueva: qué hay que hacer", "Caminata vespertina");
    pulsar(&v, Key::Return);
    let filas: Vec<_> = d.get_tareas().iter().map(|f| (f.nombre.to_string(), f.numero, f.alerta)).collect();
    assert_eq!(filas, [("Registro de sueño".into(), 0, true), ("Caminata vespertina".into(), 0, false)]);
    recorrer(&v, "tareas");
    for (boton, estado) in [("Marcar como hecha", 1), ("Marcar como pendiente", 0), ("Cancelar la tarea", 2)]
    {
        oprimir(&v, "Tareas, por fecha límite");
        assert!(enfocado(&v).unwrap().starts_with("Marcar"));
        if estado == 1 {
            recorrer(&v, "tarea");
        }
        oprimir(&v, boton);
        dice("", "tarea");
        let fila = d.get_tareas().row_data(0).unwrap();
        assert_eq!((fila.numero, fila.alerta), (estado, estado == 0));
    }
    recorrer(&v, "tareas-cancelada");

    // Bloquear dice qué se perdió y no deja nada en la ventana ni, legible, en el disco.
    teclear_en(&v, "Tarea nueva: qué hay que hacer", "a medias");
    acciones.invoke_bloquear();
    dice("", "tarea_perdida");
    assert_eq!((d.get_tareas().row_count(), d.get_adjuntos().row_count()), (0, 0));
    assert!(d.get_tarea_nueva().is_empty() && d.get_tarea() == Fila::default());
    let secretos = [
        "encefalograma",
        "Polisomnogr",
        "Carta escolar",
        "parsimonioso",
        "%PDF",
        "Trajo un",
        "Registro de sue",
        "vespertina",
    ];
    nada_legible(&[c.de("datos")], &secretos);
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Cancelar un anexo con adjuntos pregunta; con un Intro de más todo sigue ahí.
fn pregunta_sin_peligro_con_aviso(v: &Ventana) {
    let d = v.global::<Datos>();
    oprimir(v, "Cancelar");
    assert_eq!((d.get_confirmar(), enfocado(v).as_deref()), (Confirmar::Olvidar, Some("Seguir escribiendo")));
    captura(v, "anexo-descartar-al-abrir");
    pulsar(v, Key::Return);
    assert_eq!((d.get_confirmar(), d.get_adjuntos_anexo()), (Confirmar::Nada, 1));
}

/// Lo que no se deshace en la agenda se abre con el foco en `no`: un Intro de más no hace nada.
fn pregunta_en_la_agenda(v: &Ventana, boton: &str, cual: Confirmar, no: &str, pantalla: &str) {
    let d = v.global::<Datos>();
    let antes = || (d.get_vista_agenda(), d.get_cita(), d.get_forma_lugar());
    let como_estaba = antes();
    oprimir(v, boton);
    assert_eq!((d.get_confirmar(), enfocado(v).as_deref()), (cual, Some(no)));
    recorrer(v, pantalla);
    oprimir(v, no);
    assert_eq!((d.get_confirmar(), antes()), (Confirmar::Nada, como_estaba), "{pantalla}");
    oprimir(v, boton);
}

/// La agenda entera, desde una vacía. 2031 queda lejos: nada depende del día en que corre la prueba.
#[test]
fn la_agenda_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("agenda");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let dice = |error: &str, aviso: &str| {
        assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), (error, aviso));
    };
    let vista = |cual: VistaAgenda| assert_eq!(d.get_vista_agenda(), cual);
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    con_expediente(&app);

    // Sin horario ni tipos no se puede agendar, y dice qué falta.
    oprimir(&v, "Agenda");
    assert_eq!(d.get_agenda_falta(), 1);
    recorrer(&v, "agenda-vacia");

    // Horario.
    oprimir(&v, "Configurar");
    recorrer(&v, "agenda-horario-vacio");
    reemplazar(&v, "Desde", "nueve");
    pulsar(&v, Key::Return);
    dice("hora", "");
    reemplazar(&v, "Desde", "19:00");
    oprimir(&v, "Agregar horario");
    dice("horario", "");
    reemplazar(&v, "Desde", "9:00");
    reemplazar(&v, "Descanso entre citas (minutos)", "mucho");
    oprimir(&v, "Agregar horario");
    dice("descanso_minutos", "");
    let festivos = "Trabajo los días festivos oficiales";
    ir(&v, festivos);
    pulsar(&v, " ");
    assert_eq!(
        (d.get_error().as_str(), d.get_festivos()),
        ("descanso_minutos", false),
        "la casilla no miente"
    );
    reemplazar(&v, "Descanso entre citas (minutos)", "10");
    oprimir(&v, "Agregar horario");
    dice("", "horario");
    let dias = || d.get_reglas().iter().map(|r| r.numero).collect::<Vec<_>>();
    assert_eq!((dias(), d.get_descanso().as_str()), (vec![0, 1, 2, 3, 4], "10"));
    ir(&v, festivos);
    pulsar(&v, " ");
    assert!(d.get_festivos());
    pulsar(&v, " ");
    assert!(!d.get_festivos());
    ir(&v, "Días");
    [Key::DownArrow; 6].into_iter().for_each(|t| pulsar(&v, t));
    oprimir(&v, "Agregar horario");
    assert_eq!(dias(), [0, 1, 2, 3, 4, 5]);
    recorrer(&v, "agenda-horario");
    ir(&v, "Horario de la semana");
    [Key::End, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
    assert_eq!(dias(), [0, 1, 2, 3, 4]);

    // Un día libre completo y un horario extra.
    oprimir(&v, "Días libres");
    recorrer(&v, "agenda-libres-vacio");
    teclear_en(&v, "Primer día", "15-01-2031");
    pulsar(&v, Key::Return);
    dice("fecha", "");
    reemplazar(&v, "Primer día", "15/01/2031");
    oprimir(&v, "Agregar");
    dice("", "excepcion");
    assert_eq!(d.get_excepciones().row_data(0).unwrap().detalle, "15/01/2031 0:00 – 16/01/2031 0:00");
    ir(&v, "Qué es");
    pulsar(&v, Key::DownArrow);
    teclear_en(&v, "Primer día", "11/01/2031");
    oprimir(&v, "Agregar");
    dice("hora", "");
    teclear_en(&v, "Desde las", "10:00");
    teclear_en(&v, "Hasta las", "9:00");
    oprimir(&v, "Agregar");
    dice("excepcion", "");
    reemplazar(&v, "Hasta las", "14:00");
    oprimir(&v, "Agregar");
    dice("", "excepcion");
    assert_eq!(d.get_excepciones().row_count(), 2);
    recorrer(&v, "agenda-libres");
    // Quitar uno no se lleva lo que se está escribiendo.
    teclear_en(&v, "Primer día", "20/01/2031");
    oprimir(&v, "Agregar");
    teclear_en(&v, "Primer día", "21/01");
    ir(&v, "Días libres y horario extra");
    [Key::End, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
    dice("", "excepcion_quitada");
    assert_eq!((d.get_forma_libre().desde_fecha.as_str(), d.get_agenda_tocada()), ("21/01", true));
    assert_eq!(d.get_excepciones().row_count(), 2);
    oprimir(&v, "Tipos de cita");
    assert!(d.get_descartar());
    recorrer(&v, "agenda-descartar");
    oprimir(&v, "Descartar cambios");

    // Tipos de cita.
    vista(VistaAgenda::Tipos);
    recorrer(&v, "agenda-tipos-vacio");
    oprimir(&v, "Nuevo tipo de cita");
    pulsar(&v, Key::Return);
    dice("precio", "");
    teclear_en(&v, "Precio en pesos", "1,250.50");
    pulsar(&v, Key::Return);
    dice("tipo_nombre", "");
    recorrer(&v, "agenda-tipo");
    teclear_en(&v, "Nombre del tipo", "Terapia Girasol");
    reemplazar(&v, "Duración en minutos", "2");
    pulsar(&v, Key::Return);
    dice("tipo_duracion", "");
    reemplazar(&v, "Duración en minutos", "60");
    ir(&v, "Prueba que se aplica");
    pulsar(&v, Key::DownArrow);
    oprimir(&v, "Guardar");
    dice("", "tipo");
    oprimir(&v, "Nuevo tipo de cita");
    teclear_en(&v, "Nombre del tipo", "Videollamada Tulipán");
    teclear_en(&v, "Precio en pesos", "900");
    for (lista, veces) in [("Modalidad", 1), ("Color en la agenda", 4)] {
        ir(&v, lista);
        (0..veces).for_each(|_| pulsar(&v, Key::DownArrow));
    }
    oprimir(&v, "Guardar");
    assert_eq!(nombres(d.get_tipos()), ["Terapia Girasol", "Videollamada Tulipán"]);
    recorrer(&v, "agenda-tipos");
    ir(&v, "Tipos de cita");
    // El primero que se llama así es la pestaña; la lista va después.
    pulsar(&v, Key::Tab);
    acciones.invoke_abrir_tipo(d.get_tipos().row_data(0).unwrap().uid);
    let f = d.get_forma_tipo();
    assert_eq!((f.nombre.as_str(), f.precio.as_str(), f.prueba), ("Terapia Girasol", "1,250.50", 1));
    oprimir(&v, "Cancelar");

    // Consultorios y salas.
    oprimir(&v, "Consultorios");
    recorrer(&v, "agenda-lugares-vacio");
    oprimir(&v, "Nuevo consultorio");
    pulsar(&v, Key::Return);
    dice("consultorio_nombre", "");
    teclear_en(&v, "Nombre", "Casa Jacaranda");
    teclear_en(&v, "Dirección (opcional)", "Callejón Imaginario 9");
    oprimir(&v, "Guardar");
    dice("", "lugar");
    for sala in ["Sala Colibrí", "Sala Ocelote"] {
        ir(&v, "Consultorios y salas");
        [Key::Home, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
        recorrer(&v, "agenda-lugar");
        oprimir(&v, "Agregar una sala");
        assert_eq!(enfocado(&v).as_deref(), Some("Nombre de la sala"));
        pulsar(&v, Key::Return);
        dice("sala_nombre", "");
        escribir(&v, sala);
        pulsar(&v, Key::Return);
        dice("", "sala");
    }
    assert_eq!(nombres(d.get_lugares()), ["Casa Jacaranda", "Sala Colibrí", "Sala Ocelote"]);
    recorrer(&v, "agenda-lugares");
    let borrar_sala = || {
        ir(&v, "Consultorios y salas");
        [Key::Home, Key::DownArrow, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
        pregunta_en_la_agenda(&v, "Borrar", Confirmar::Borrar, "No borrar", "agenda-lugar-borrar");
        oprimir(&v, "Sí, borrar");
    };

    // Una cita nueva.
    oprimir(&v, "Volver a la agenda");
    assert_eq!(d.get_agenda_falta(), 0);
    let nueva = |fecha: &str, hora: &str| {
        oprimir(&v, "Nueva cita");
        assert_eq!(enfocado(&v).as_deref(), Some("Buscar por nombre, teléfono o CURP"));
        escribir(&v, "farol");
        oprimir(&v, "¿De quién es la cita?");
        assert_eq!(enfocado(&v).as_deref(), Some("Fecha (día/mes/año)"));
        reemplazar(&v, "Fecha (día/mes/año)", fecha);
        teclear_en(&v, "Hora (de 0:00 a 23:59)", hora);
    };
    let baja = |lista: &str| {
        ir(&v, lista);
        pulsar(&v, Key::DownArrow);
    };
    let dejar = || {
        oprimir(&v, "Cancelar");
        oprimir(&v, "Descartar cambios");
    };
    oprimir(&v, "Nueva cita");
    recorrer(&v, "agenda-elegir-paciente");
    ir(&v, "Buscar por nombre, teléfono o CURP");
    escribir(&v, "nadie así");
    assert_eq!(d.get_candidatos().row_count(), 0);
    oprimir(&v, "Cancelar");
    nueva("06/01/2031", "10");
    pulsar(&v, Key::Return);
    dice("hora", "");
    recorrer(&v, "agenda-cita-nueva");
    reemplazar(&v, "Hora (de 0:00 a 23:59)", "10:00");
    oprimir(&v, "Agendar");
    dice("", "cita");
    vista(VistaAgenda::Dia);
    let citas = || d.get_citas().iter().map(|c| (c.hora.to_string(), c.estado)).collect::<Vec<_>>();
    assert_eq!(citas(), [("10:00".into(), 1)]);
    recorrer(&v, "agenda-dia");

    // Cada choque dice cuál es, no agenda y no borra lo escrito.
    nueva("06/01/2031", "10:30");
    let choca = |codigo: &str| {
        oprimir(&v, "Agendar");
        dice(codigo, "");
        vista(VistaAgenda::Nueva);
    };
    choca("consultorio");
    recorrer(&v, "agenda-choque");
    baja("Sala");
    choca("terapeuta");
    reemplazar(&v, "Hora (de 0:00 a 23:59)", "11:05");
    choca("descanso");
    for (fecha, hora) in
        [("06/01/2031", "17:30"), ("15/01/2031", "12:00"), ("12/01/2031", "12:00"), ("03/02/2031", "12:00")]
    {
        reemplazar(&v, "Fecha (día/mes/año)", fecha);
        reemplazar(&v, "Hora (de 0:00 a 23:59)", hora);
        choca("fuera_de_horario");
    }
    // El horario extra sí deja; y en línea no lleva sala.
    reemplazar(&v, "Fecha (día/mes/año)", "11/01/2031");
    baja("Tipo de cita");
    assert!(d.get_sin_sala() && d.get_salas().row_count() == 0);
    ir(&v, "Ya está confirmada con el paciente");
    pulsar(&v, " ");
    recorrer(&v, "agenda-cita-en-linea");
    oprimir(&v, "Agendar");
    dice("", "cita");
    assert_eq!(citas(), [("12:00".into(), 0)]);

    // Una serie: si una fecha no se puede, no se agenda ninguna y dice cuáles.
    nueva("13/01/2031", "16:00");
    baja("Repetir");
    reemplazar(&v, "Cuántas citas (2 a 52)", "53");
    oprimir(&v, "Agendar la serie");
    dice("regla", "");
    reemplazar(&v, "Cuántas citas (2 a 52)", "4");
    oprimir(&v, "Agendar la serie");
    dice("serie", "");
    let choques: Vec<_> = d.get_choques().iter().map(|f| (f.nombre, f.detalle)).collect();
    assert_eq!(choques, [("03/02/2031".into(), "fuera_de_horario".into())]);
    recorrer(&v, "agenda-serie-choques");
    oprimir(&v, "Corregir la serie");
    recorrer(&v, "agenda-serie");
    reemplazar(&v, "Cuántas citas (2 a 52)", "3");
    oprimir(&v, "Agendar la serie");
    dice("", "serie");
    assert_eq!((d.get_numero(), citas()), (3, vec![("16:00".into(), 1)]));

    // El mes: se recorre con las flechas y abre el día.
    oprimir(&v, "Mes");
    recorrer(&v, "agenda-mes");
    let con_citas = || d.get_dias().iter().filter(|x| x.citas > 0).map(|x| x.numero).collect::<Vec<_>>();
    assert_eq!(con_citas(), [6, 11, 13, 20, 27]);
    ir(&v, "Días del mes");
    [Key::Home, Key::DownArrow, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
    vista(VistaAgenda::Dia);
    assert_eq!((d.get_agenda_dia().numero, citas()), (6, vec![("10:00".into(), 1)]));
    oprimir(&v, "Semana");
    assert_eq!(citas().len(), 2);
    recorrer(&v, "agenda-semana");

    // Con las flechas y con Intro se abre; confirmar, no asistió, reagendar.
    let abrir = |tecla: Key| {
        ir(&v, "Citas, por hora");
        [tecla, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
        vista(VistaAgenda::Cita);
    };
    abrir(Key::End);
    assert_eq!((d.get_cita().horas.as_str(), d.get_cita().sala.as_str()), ("12:00–12:50", ""));
    oprimir(&v, "Confirmar");
    dice("", "confirmada");
    recorrer(&v, "agenda-cita");
    oprimir(&v, "No asistió");
    dice("", "no_asistio");
    oprimir(&v, "Volver a la agenda");
    abrir(Key::Home);
    assert_eq!(d.get_cita().sala, "Casa Jacaranda · Sala Colibrí");
    oprimir(&v, "Reagendar");
    recorrer(&v, "agenda-reagendar");
    reemplazar(&v, "Hora (de 0:00 a 23:59)", "18:00");
    oprimir(&v, "Guardar el cambio");
    dice("fuera_de_horario", "");
    vista(VistaAgenda::Mover);
    reemplazar(&v, "Fecha (día/mes/año)", "07/01/2031");
    reemplazar(&v, "Hora (de 0:00 a 23:59)", "13:00");
    baja("Sala");
    oprimir(&v, "Guardar el cambio");
    dice("", "movida");
    assert_eq!((d.get_cita().numero, d.get_cita().horas.as_str()), (7, "13:00–14:00"));
    assert_eq!(d.get_cita().sala, "Casa Jacaranda · Sala Ocelote");

    // Atendida: pregunta, y luego ya no hay con qué moverla.
    let volver = "Volver a la cita";
    pregunta_en_la_agenda(&v, "Atendida", Confirmar::Atendida, volver, "agenda-atendida-pregunta");
    oprimir(&v, "Sí, se atendió");
    dice("", "atendida");
    assert!(ElementHandle::find_by_accessible_label(&v, "Reagendar").next().is_none());
    recorrer(&v, "agenda-atendida");
    oprimir(&v, "Volver a la agenda");

    // Cancelar una y luego las que faltan de la serie.
    acciones.invoke_periodo(1);
    abrir(Key::Home);
    pregunta_en_la_agenda(&v, "Cancelar cita", Confirmar::CancelarCita, volver, "agenda-cancelar");
    oprimir(&v, "Sí, cancelar la cita");
    dice("", "cancelada");
    assert_eq!(d.get_cita().estado, 2);
    oprimir(&v, "Volver a la agenda");
    oprimir(&v, "Siguiente");
    abrir(Key::Home);
    let boton = "Cancelar las que faltan";
    pregunta_en_la_agenda(&v, boton, Confirmar::CancelarSerie, volver, "agenda-cancelar-serie");
    oprimir(&v, "Sí, cancelar las que faltan");
    dice("", "serie_cancelada");
    assert_eq!(d.get_numero(), 2);
    oprimir(&v, "Volver a la agenda");
    captura(&v, "agenda-semana-cancelada");
    oprimir(&v, "Mes");
    assert_eq!(con_citas(), [7, 11]);

    // Una sala que ya tuvo citas no se borra.
    oprimir(&v, "Configurar");
    oprimir(&v, "Consultorios");
    borrar_sala();
    dice("conflicto", "");
    oprimir(&v, "Cancelar");
    oprimir(&v, "Nuevo consultorio");
    teclear_en(&v, "Nombre", "Aaa Provisional");
    oprimir(&v, "Guardar");
    ir(&v, "Consultorios y salas");
    [Key::Home, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
    pregunta_en_la_agenda(&v, "Borrar", Confirmar::Borrar, "No borrar", "agenda-consultorio-borrar");
    oprimir(&v, "Sí, borrar");
    dice("", "borrado");
    assert_eq!(d.get_lugares().row_count(), 3);

    // Salir con una cita a medias pregunta; bloquearse la pierde, y lo dice.
    oprimir(&v, "Volver a la agenda");
    nueva("08/01/2031", "9:00");
    oprimir(&v, "Pacientes");
    assert!(d.get_descartar());
    oprimir(&v, "Seguir escribiendo");
    assert_eq!((d.get_pantalla(), d.get_forma_cita().hora.as_str()), (Pantalla::Agenda, "9:00"));
    dejar();
    assert!(!d.get_agenda_tocada());
    nueva("08/01/2031", "9:00");
    acciones.invoke_suspender();
    dice("", "agenda_perdida");
    assert_eq!((d.get_forma_cita(), d.get_cita()), (FormaCita::default(), CitaAbierta::default()));
    assert_eq!((d.get_lugares().row_count(), d.get_citas().row_count()), (0, 0));

    let secretos = [
        "Zoraida",
        "Farol",
        "Girasol",
        "Tulip",
        "Jacaranda",
        "Imaginario",
        "Colibr",
        "Ocelote",
        "Provisional",
        "1,250",
        "125050",
        "gad7",
        "en_linea",
    ];
    nada_legible(&[c.de("datos")], &secretos);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Los datos de cada recibo son, uno por uno, los que arma el código de Monali: `frontend/src/pdf/muestras.test.ts`. Se
/// vuelven a generar con `make lite-muestras`.
#[test]
fn los_recibos_dicen_lo_mismo_que_en_monali() {
    use monali_nucleo::pagos::{Metodo, Pago, Recibo, Tipo};
    plataforma();
    let c = Carpetas::nuevas("recibos");
    let (v, _app) = abrir_ventana(c.de("datos"));
    let muestra: serde_json::Value =
        serde_json::from_str(include_str!("../../nucleo/tests/muestras/recibo.json")).unwrap();
    let segundos =
        |v: &serde_json::Value| v.as_str().unwrap().parse::<jiff::Timestamp>().unwrap().as_second();
    let texto = |v: &serde_json::Value| v.as_str().unwrap().to_owned();
    let casos = muestra["casos"].as_array().unwrap();
    assert_eq!(casos.len(), 4);
    for caso in casos {
        let (e, datos) = (&caso["entrada"], &caso["datos"]);
        let (r, idioma) = (&e["recibo"], datos["idioma"].as_str().unwrap());
        slint::select_bundled_translation(if idioma == "en" { "en" } else { "" }).unwrap();
        let yo = monali_nucleo::perfil::Perfil {
            nombre: texto(&e["yo"]["nombre"]),
            cedula: texto(&e["yo"]["cedula"]),
            consultorio: texto(&e["organizacion"]),
            zona: "America/Mexico_City".into(),
        };
        let pago = Pago {
            uid: String::new(),
            numero: r["numero"].as_i64().unwrap(),
            cita: String::new(),
            monto: monali_nucleo::dinero::centavos(r["monto"].as_str().unwrap()).unwrap(),
            tipo: Tipo::TODOS.into_iter().find(|t| r["tipo"] == t.codigo()).unwrap(),
            metodo: Metodo::TODOS.into_iter().find(|m| r["metodo"] == m.codigo()).unwrap(),
            pagado: segundos(&r["fecha"]),
            anulado: r["anulado"].as_bool().unwrap().then_some(1),
        };
        let recibo = Recibo {
            pago,
            paciente: texto(&r["paciente"]),
            concepto: texto(&r["concepto"]),
            inicio: segundos(&r["cita"]),
        };
        let nuestros =
            crate::dinero::datos_recibo(&v.global::<Textos>(), &yo, &recibo, segundos(&e["ahora"]));
        assert_eq!(&nuestros, datos, "{}", caso["nombre"]);
    }
    // Los doce meses y las horas de todo el día, en los dos idiomas.
    let zona = jiff::tz::TimeZone::get("America/Mexico_City").unwrap();
    let fechas = muestra["fechas"].as_array().unwrap();
    assert_eq!(fechas.len(), 24);
    for f in fechas {
        slint::select_bundled_translation(if f["idioma"] == "en" { "en" } else { "" }).unwrap();
        let nuestra = crate::dinero::fecha_y_hora(&v.global::<Textos>(), segundos(&f["instante"]), &zona);
        assert_eq!(f["texto"], nuestra);
    }
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Cobrar una cita, ver su recibo y anularlo.
#[test]
fn los_pagos_con_puro_teclado() {
    use monali_nucleo::citas::{Estado, Pedido};
    use monali_nucleo::servicios::{Consultorio, Modalidad, Sala, Tipo};
    plataforma();
    let c = Carpetas::nuevas("pagos");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let dice = |error: &str, aviso: &str| {
        assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), (error, aviso));
    };
    let vista = |cual: VistaAgenda| assert_eq!(d.get_vista_agenda(), cual);
    let cuenta = || {
        let c = d.get_cuenta();
        [c.precio, c.pagado, c.saldo].map(|t| t.to_string())
    };
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    con_expediente(&app);
    let mut cita = String::new();
    assert!(app.con(|_, s| {
        let b = &s.boveda;
        let en = b.guardar_consultorio(&Consultorio { nombre: "Casa".into(), ..Default::default() })?;
        let sala = b.guardar_sala(&en, &Sala { nombre: "Uno".into(), ..Default::default() })?;
        let tipo = b.guardar_tipo(&Tipo {
            uid: String::new(),
            nombre: "Terapia Girasol".into(),
            duracion: 50,
            precio: 125_050,
            color: "#6A3FB0".into(),
            modalidad: Modalidad::Presencial,
            prueba: String::new(),
            activo: true,
        })?;
        let dia = jiff::civil::date(2031, 1, 6);
        b.agregar_excepcion(dia.at(9, 0, 0, 0), dia.at(18, 0, 0, 0), true)?;
        let paciente = &s.pacientes[0].uid;
        let (inicio, estado) = (dia.at(10, 0, 0, 0), Estado::Confirmada);
        cita = b.agendar(&Pedido { paciente, tipo: &tipo, sala: Some(&sala), inicio, estado })?;
        Ok(())
    }));
    oprimir(&v, "Agenda");
    acciones.invoke_abrir_cita(cita.as_str().into());
    assert_eq!(cuenta(), ["$1,250.50", "$0.00", "$1,250.50"]);
    recorrer(&v, "pagos-cita");
    oprimir(&v, "Pagos");
    vista(VistaAgenda::Pagos);
    assert_eq!(enfocado(&v).as_deref(), Some("Monto en pesos"));
    recorrer(&v, "pagos-vacios");

    // Lo que no es un monto no se cobra ni se borra.
    ir(&v, "Monto en pesos");
    for malo in ["", "0", "12,5", "mil"] {
        reemplazar(&v, "Monto en pesos", malo);
        pulsar(&v, Key::Return);
        dice("monto", "");
        assert_eq!((d.get_pagos().row_count(), d.get_forma_pago().monto.as_str()), (0, malo));
    }
    reemplazar(&v, "Monto en pesos", "300.10");
    ir(&v, "Método");
    pulsar(&v, Key::DownArrow);
    oprimir(&v, "Registrar pago");
    dice("", "pago");
    assert_eq!(cuenta(), ["$1,250.50", "$300.10", "$950.40"]);
    assert_eq!((d.get_forma_pago(), d.get_agenda_tocada()), (FormaPago::default(), false));
    // Se puede cobrar de más.
    teclear_en(&v, "Monto en pesos", "$1,000");
    ir(&v, "Tipo");
    pulsar(&v, Key::DownArrow);
    oprimir(&v, "Registrar pago");
    assert_eq!(cuenta(), ["$1,250.50", "$1,300.10", "-$49.60"]);
    let pagos = || {
        let textos = v.global::<Textos>();
        let uno = |f: Fila| (f.numero, textos.invoke_pago(f.clone()).to_string(), f.alerta);
        d.get_pagos().iter().map(uno).collect::<Vec<_>>()
    };
    let mut hoy = String::new();
    assert!(app.con(|_, s| {
        hoy = crate::citas::escribir_fecha(monali_nucleo::agenda::hoy(&s.boveda.perfil()?.zona()));
        Ok(())
    }));
    let anticipo = format!("Anticipo · Transferencia · $300.10 · {hoy}");
    let pago = format!("Pago · Efectivo · $1,000.00 · {hoy}");
    assert_eq!(pagos(), [(1, anticipo.clone(), false), (2, pago.clone(), false)]);
    recorrer(&v, "pagos");

    // Con uno a medias, abrir un recibo pregunta.
    let abrir = |tecla: Key| {
        ir(&v, "Recibos");
        [tecla, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
    };
    teclear_en(&v, "Monto en pesos", "7");
    abrir(Key::End);
    assert!(d.get_descartar());
    oprimir(&v, "Seguir escribiendo");
    assert_eq!(d.get_forma_pago().monto, "7");
    abrir(Key::End);
    oprimir(&v, "Descartar cambios");
    vista(VistaAgenda::Pago);
    assert_eq!(enfocado(&v).as_deref(), Some("Recibo en PDF"));
    recorrer(&v, "pagos-recibo");
    let (bytes, nombre) = app.pdf_del_recibo().unwrap();
    assert!(bytes.starts_with(b"%PDF"));
    assert_eq!(nombre, "recibo-2.pdf");

    // Anular pregunta con el foco en lo que no hace nada, y solo se puede una vez.
    pregunta_en_la_agenda(&v, "Anular", Confirmar::Anular, "No anular", "pagos-anular");
    oprimir(&v, "Sí, anular");
    dice("", "anulado");
    assert_eq!(cuenta(), ["$1,250.50", "$300.10", "$950.40"]);
    assert!(ElementHandle::find_by_accessible_label(&v, "Anular").next().is_none());
    recorrer(&v, "pagos-recibo-anulado");
    acciones.invoke_anular_pago();
    dice("anulado", "");
    assert!(app.pdf_del_recibo().is_some(), "el recibo de uno anulado también sale");
    oprimir(&v, "Volver a los pagos");
    assert_eq!(pagos(), [(1, anticipo, false), (2, pago, true)]);
    teclear_en(&v, "Monto en pesos", "950.40");
    pulsar(&v, Key::Return);
    assert_eq!((d.get_cuenta().saldo.as_str(), pagos()[2].0), ("$0.00", 3));
    recorrer(&v, "pagos-anulado");

    // Una cancelada ya no se cobra, y conserva lo pagado.
    oprimir(&v, "Volver a la cita");
    oprimir(&v, "Cancelar cita");
    oprimir(&v, "Sí, cancelar la cita");
    oprimir(&v, "Pagos");
    assert!(ElementHandle::find_by_accessible_label(&v, "Registrar pago").next().is_none());
    assert_eq!((pagos().len(), d.get_cuenta().pagado.as_str()), (3, "$1,250.50"));
    recorrer(&v, "pagos-cancelada");
    acciones.invoke_cobrar();
    dice("monto", "");

    // Bloquearse con uno a medias lo dice, y no deja nada en la ventana.
    d.set_agenda_tocada(true);
    acciones.invoke_suspender();
    dice("", "agenda_perdida");
    assert_eq!((d.get_pagos().row_count(), d.get_cuenta()), (0, CuentaAbierta::default()));
    assert_eq!((d.get_pago(), d.get_forma_pago()), (Fila::default(), FormaPago::default()));
    nada_legible(&[c.de("datos")], &["Zoraida", "Farol", "Girasol", "Ada Inventada", "recibo-2"]);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// Gastos únicos y mensuales, y las cuentas de un periodo.
#[test]
fn las_finanzas_con_puro_teclado() {
    plataforma();
    let c = Carpetas::nuevas("finanzas");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    let dice = |error: &str, aviso: &str| {
        assert_eq!((d.get_error().as_str(), d.get_aviso().as_str()), (error, aviso));
    };
    let resumen = || {
        let r = d.get_resumen();
        [r.cobrado, r.pendiente, r.gastos, r.utilidad].map(|t| t.to_string())
    };
    let rango = || (d.get_resumen().desde.to_string(), d.get_resumen().hasta.to_string());
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    let mut mes = (String::new(), String::new());
    assert!(app.con(|_, s| {
        let hoy = monali_nucleo::agenda::hoy(&s.boveda.perfil()?.zona());
        mes = (
            crate::citas::escribir_fecha(hoy.first_of_month()),
            crate::citas::escribir_fecha(hoy.last_of_month()),
        );
        Ok(())
    }));
    oprimir(&v, "Finanzas");
    assert_eq!((d.get_pantalla(), rango()), (Pantalla::Finanzas, mes.clone()));
    assert_eq!(resumen(), ["$0.00"; 4]);
    recorrer(&v, "finanzas-vacias");

    // Un periodo escrito, y los meses.
    let (desde, hasta) = ("Desde (día/mes/año)", "Hasta (día/mes/año)");
    for (primero, ultimo, error) in [
        ("01-01-2031", "31/01/2031", "fecha"),
        ("02/01/2031", "01/01/2031", "rango"),
        ("31/02/2031", "x", "fecha"),
    ] {
        reemplazar(&v, desde, primero);
        reemplazar(&v, hasta, ultimo);
        oprimir(&v, "Ver");
        dice(error, "");
        assert_eq!(
            (rango(), d.get_finanzas_desde().as_str()),
            (mes.clone(), primero),
            "lo que se ve no cambió"
        );
    }
    reemplazar(&v, desde, "31/01/2031");
    reemplazar(&v, hasta, "31/01/2031");
    pulsar(&v, Key::Return);
    dice("", "");
    assert_eq!(rango(), ("31/01/2031".into(), "31/01/2031".into()));
    oprimir(&v, "Mes siguiente");
    assert_eq!(rango(), ("01/02/2031".into(), "28/02/2031".into()));
    oprimir(&v, "Mes anterior");
    assert_eq!(rango(), ("01/01/2031".into(), "31/01/2031".into()));

    // Un gasto: cada cosa que falta dice cuál es, y no se borra lo demás.
    oprimir(&v, "Nuevo gasto");
    assert_eq!(enfocado(&v).as_deref(), Some("Concepto"));
    assert_eq!(d.get_forma_gasto().fecha, "01/01/2031");
    recorrer(&v, "finanzas-gasto-nuevo");
    oprimir(&v, "Guardar gasto");
    dice("monto", "");
    teclear_en(&v, "Monto en pesos", "6,500.55");
    pulsar(&v, Key::Return);
    dice("concepto", "");
    teclear_en(&v, "Concepto", "Renta del Quiosco");
    reemplazar(&v, "Fecha (día/mes/año)", "31/01/2031");
    ir(&v, "Se repite cada mes");
    pulsar(&v, " ");
    let ultimo = "Último día en que se repite (opcional)";
    teclear_en(&v, ultimo, "30/01/2031");
    oprimir(&v, "Guardar gasto");
    dice("hasta", "");
    reemplazar(&v, ultimo, "31/03/2031");
    pasan(1); // la casilla termina de pintarse
    recorrer(&v, "finanzas-gasto-mensual");
    oprimir(&v, "Guardar gasto");
    dice("", "gasto");
    assert_eq!(nombres(d.get_gastos()), ["Renta del Quiosco"]);
    let fila = d.get_gastos().row_data(0).unwrap();
    assert_eq!((fila.numero, fila.detalle.as_str()), (8, "$6,500.55 · 31/01/2031 – 31/03/2031"));
    assert_eq!(resumen(), ["$0.00", "$0.00", "$6,500.55", "-$6,500.55"]);
    oprimir(&v, "Nuevo gasto");
    teclear_en(&v, "Concepto", "Lámpara Zafiro");
    ir(&v, "Categoría");
    [Key::DownArrow; 3].into_iter().for_each(|t| pulsar(&v, t));
    teclear_en(&v, "Monto en pesos", "$99.45");
    pulsar(&v, Key::Return);
    assert_eq!(nombres(d.get_gastos()), ["Lámpara Zafiro", "Renta del Quiosco"]);
    assert_eq!(resumen()[2], "$6,600.00");
    recorrer(&v, "finanzas");

    // El mensual también cae en febrero, el 28; en abril ya no.
    for (veces, gastos) in [(1, "$6,500.55"), (2, "$0.00")] {
        (0..veces).for_each(|_| acciones.invoke_mover_mes(1));
        assert_eq!(resumen()[2], gastos);
    }
    (0..3).for_each(|_| acciones.invoke_mover_mes(-1));

    // Editar.
    let abrir = |tecla: Key| {
        ir(&v, "Gastos del periodo");
        [tecla, Key::Return].into_iter().for_each(|t| pulsar(&v, t));
        assert_eq!(enfocado(&v).as_deref(), Some("Concepto"));
    };
    abrir(Key::Home);
    let f = d.get_forma_gasto();
    assert_eq!((f.concepto.as_str(), f.categoria, f.monto.as_str()), ("Lámpara Zafiro", 3, "99.45"));
    recorrer(&v, "finanzas-gasto");
    reemplazar(&v, "Monto en pesos", "100");
    oprimir(&v, "Cancelar");
    assert!(d.get_descartar());
    recorrer(&v, "finanzas-descartar");
    oprimir(&v, "Seguir escribiendo");
    assert_eq!(d.get_forma_gasto().monto, "100");
    oprimir(&v, "Guardar gasto");
    dice("", "gasto");
    assert_eq!(resumen()[2], "$6,600.55");

    // Borrar pregunta, con el foco en lo que no hace nada.
    abrir(Key::End);
    oprimir(&v, "Borrar");
    assert_eq!((d.get_confirmar(), enfocado(&v).as_deref()), (Confirmar::Borrar, Some("No borrar")));
    recorrer(&v, "finanzas-borrar");
    oprimir(&v, "No borrar");
    assert_eq!(
        (d.get_confirmar(), d.get_forma_gasto().concepto.as_str()),
        (Confirmar::Nada, "Renta del Quiosco")
    );
    oprimir(&v, "Borrar");
    oprimir(&v, "Sí, borrar");
    dice("", "gasto_borrado");
    assert_eq!(
        (nombres(d.get_gastos()), resumen()[3].clone()),
        (vec!["Lámpara Zafiro".into()], "-$100.00".into())
    );

    // Salir con uno a medias pregunta, y lleva a donde se iba; bloquearse lo pierde y lo dice.
    oprimir(&v, "Nuevo gasto");
    teclear_en(&v, "Concepto", "Medias");
    oprimir(&v, "Agenda");
    assert!(d.get_descartar());
    oprimir(&v, "Descartar cambios");
    assert_eq!(d.get_pantalla(), Pantalla::Agenda);
    oprimir(&v, "Finanzas");
    assert_eq!(rango().0, "01/01/2031", "vuelve a lo que se estaba viendo");
    oprimir(&v, "Este mes");
    assert_eq!(rango(), mes);
    oprimir(&v, "Nuevo gasto");
    teclear_en(&v, "Concepto", "Medias");
    acciones.invoke_suspender();
    dice("", "gasto_perdido");
    assert_eq!((d.get_forma_gasto(), d.get_resumen()), (FormaGasto::default(), ResumenVisto::default()));
    assert_eq!((d.get_gastos().row_count(), d.get_finanzas_desde().as_str()), (0, ""));
    nada_legible(&[c.de("datos")], &["Quiosco", "Zafiro", "Medias", "concepto", "Renta", "renta"]);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
}

/// La carpeta de datos, copiada con el programa abierto y a medio escribir, es lo que queda si se cae.
#[test]
fn si_el_programa_se_cae_se_recupera_lo_escrito() {
    plataforma();
    let c = Carpetas::nuevas("caida");
    let (v, app) = abrir_ventana(c.de("datos"));
    let (d, acciones) = (v.global::<Datos>(), v.global::<Acciones>());
    app.alta("Ada Inventada", CLAVE, CLAVE);
    terminar_kit(&v, &app, &c.de("kit").join("kit.pdf"));
    let expediente: SharedString = con_expediente(&app).into();
    let caer = |a: &str| {
        copiar(&c.de("datos"), &c.de(a));
        let (v, app) = abrir_ventana(c.de(a));
        app.abrir(CLAVE);
        v.global::<Acciones>().invoke_expediente(expediente.clone());
        (v, app)
    };

    // Una nota: sin dejar de escribir, a los pocos segundos ya está en el disco.
    acciones.invoke_expediente(expediente.clone());
    oprimir(&v, "Nueva nota");
    for letra in "Trastabillando entre sueños".chars() {
        pulsar(&v, letra);
        i_slint_backend_testing::mock_elapsed_time(Duration::from_millis(250));
    }
    let (v2, app2) = caer("uno");
    let salvada = v2.global::<Datos>().get_notas().row_data(0).unwrap();
    assert!(salvada.nombre.contains("Trastabillando"), "{}", salvada.nombre);
    app2.sesion.take();
    pasan(4);
    assert!(d.get_guardado() && !d.get_guardado_a().is_empty());
    let (v2, app2) = caer("dos");
    assert!(
        v2.global::<Datos>().get_notas().row_data(0).unwrap().nombre.ends_with("Trastabillando entre sueños")
    );
    app2.sesion.take();

    // Una sección, sin que cada pocos segundos salga una versión.
    oprimir(&v, "Volver a las notas");
    oprimir(&v, "Historia clínica");
    oprimir(&v, "Editar");
    escribir(&v, "Creció en Tepoztlán");
    pasan(4);
    escribir(&v, ", con su abuela");
    pasan(4);
    let (v2, app2) = caer("tres");
    let d2 = v2.global::<Datos>();
    oprimir(&v2, "Historia clínica");
    assert_eq!((d2.get_aviso().as_str(), d2.get_versiones().row_count()), ("recuperado", 0));
    assert_eq!(d2.get_texto(), "Creció en Tepoztlán, con su abuela");
    recorrer(&v2, "seccion-recuperada");
    oprimir(&v2, "Guardar versión nueva");
    oprimir(&v2, "Medicación");
    oprimir(&v2, "Historia clínica");
    assert_eq!((d2.get_editando(), d2.get_versiones().row_count()), (false, 1));
    app2.sesion.take();
    // Cancelar sí lo borra.
    oprimir(&v, "Cancelar");
    let (v2, app2) = caer("cuatro");
    oprimir(&v2, "Historia clínica");
    assert!(!v2.global::<Datos>().get_editando());
    app2.sesion.take();

    nada_legible(&["datos", "uno", "dos", "tres"].map(|n| c.de(n)), &["Trastabillando", "Tepoztl", "abuela"]);
    app.sesion.take(); // Windows no borra archivos abiertos
    std::fs::remove_dir_all(&c.0).unwrap();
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
        let tipo = s.boveda.tipos().unwrap().into_iter().find(|t| t.nombre == "Sesión en línea").unwrap();
        let (inicio, estado) = (monali_nucleo::agenda::lunes(s.dia).at(18, 0, 0, 0), Default::default());
        let pedido = Pedido { paciente: &zoraida, tipo: &tipo.uid, sala: None, inicio, estado };
        s.boveda.agendar(&pedido).unwrap();
        move || d.get_citas().iter().any(|c| c.nombre == "Zoraida Ñúñez Farol")
    };
    let d = v.global::<Datos>();
    acciones.invoke_ir(Pantalla::Agenda);
    assert!(con_cita());
    recorrer(&v, "agenda-llena");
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
    let copiar = |de: &str, a: &str| copiar(&c.de(de), &c.de(a));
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
        include_str!("../ui/adjuntos.slint"),
        include_str!("../ui/agenda.slint"),
        include_str!("../ui/ajustes.slint"),
        include_str!("../ui/bitacora.slint"),
        include_str!("../ui/datos.slint"),
        include_str!("../ui/dinero.slint"),
        include_str!("../ui/editor.slint"),
        include_str!("../ui/expediente.slint"),
        include_str!("../ui/notas.slint"),
        include_str!("../ui/pacientes.slint"),
        include_str!("../ui/piezas.slint"),
        include_str!("../ui/plantillas.slint"),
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
    assert!(acciones.len() >= 72, "{acciones:?}");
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
        // Los choques de la agenda pasan por `choca`.
        de_dato.extend(codigo.split("choca(\"").skip(1).map(|t| t.split_once('"').unwrap().0.to_owned()));
        de_dato.extend(codigo.split("Dato(\"").skip(1).map(|t| t.split_once('"').unwrap().0.to_owned()));
    }
    assert!(de_dato.len() >= 44, "{de_dato:?}");
    for codigo in &de_dato {
        assert!(textos.contains(&format!("codigo == \"{codigo}\"")), "falta el texto de {codigo}");
    }
    // `sin_cuenta` y `contenido` no llegan a la ventana: hoy no hay desde dónde provocarlos.
    let llegan = errores.into_iter().filter(|e| !["sin_cuenta", "contenido"].contains(e));
    for codigo in acciones.into_iter().chain(llegan) {
        assert!(textos.contains(&format!("codigo == \"{codigo}\"")), "falta el texto de {codigo}");
    }
}
