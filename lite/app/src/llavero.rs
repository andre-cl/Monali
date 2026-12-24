//! El llavero del sistema como testigo de la bitácora: Secret Service en Linux, el Administrador de
//! credenciales en Windows y el Llavero en macOS.
//!
//! Guarda una entrada por cuenta, sin secretos ni nada que diga de quién es. Nunca abre un diálogo: si el
//! llavero está bloqueado o habría que preguntarle algo a la persona, es como si no contestara.

use std::sync::mpsc;
use std::time::Duration;

use monali_nucleo::testigo::{Apunte, Testigo};

/// Cómo aparece en el llavero.
const APP: &str = "Monali Lite";
/// Lo que se espera al llavero antes de seguir sin él.
const ESPERA: Duration = Duration::from_secs(1);

type Trabajo = Box<dyn FnOnce() + Send>;

/// Otro programa atiende el llavero y podría no contestar nunca: se le habla desde un solo hilo aparte, en
/// orden, y la ventana no se queda esperándolo.
pub struct Llavero(mpsc::Sender<Trabajo>);

impl Llavero {
    pub fn nuevo() -> Self {
        let (pedir, pedidos) = mpsc::channel::<Trabajo>();
        std::thread::spawn(move || pedidos.into_iter().for_each(|trabajo| trabajo()));
        Self(pedir)
    }

    fn a_tiempo<T: Send + 'static>(&self, trabajo: impl FnOnce() -> T + Send + 'static) -> Option<T> {
        let (listo, espera) = mpsc::channel();
        let trabajo = Box::new(move || drop(listo.send(trabajo())));
        self.0.send(trabajo).ok()?;
        espera.recv_timeout(ESPERA).ok()
    }
}

impl Testigo for Llavero {
    fn leer(&self, nombre: &str) -> Apunte {
        let nombre = nombre.to_owned();
        self.a_tiempo(move || sistema::leer(&nombre)).unwrap_or(Apunte::NoSeSabe)
    }

    fn escribir(&self, nombre: &str, renglon: &str) -> bool {
        let (nombre, renglon) = (nombre.to_owned(), renglon.to_owned());
        self.a_tiempo(move || sistema::escribir(&nombre, &renglon)).unwrap_or(false)
    }
}

/// Por D-Bus local, como los diálogos. El valor viaja sin cifrar dentro del equipo: no es secreto.
#[cfg(target_os = "linux")]
mod sistema {
    use std::collections::HashMap;

    use monali_nucleo::testigo::Apunte;
    use zbus::Result;
    use zbus::blocking::{Connection, Proxy, fdo::DBusProxy};
    use zbus::zvariant::{DynamicType, OwnedObjectPath, OwnedValue, Type, Value};

    use super::APP;

    const SERVICIO: &str = "org.freedesktop.secrets";
    const NADA: &str = "/";

    pub fn leer(nombre: &str) -> Apunte {
        conectar().and_then(|con| leer_en(&con, nombre)).unwrap_or(Apunte::NoSeSabe)
    }

    pub fn escribir(nombre: &str, renglon: &str) -> bool {
        conectar().and_then(|con| escribir_en(&con, nombre, renglon)).unwrap_or(false)
    }

    /// Si no hay un llavero corriendo no se arranca: al estrenarlo podría preguntar algo.
    fn conectar() -> Result<Connection> {
        let con = Connection::session()?;
        if DBusProxy::new(&con)?.name_has_owner(SERVICIO.try_into()?)? {
            Ok(con)
        } else {
            Err(zbus::Error::InterfaceNotFound)
        }
    }

    fn llamar<T>(
        con: &Connection,
        ruta: &OwnedObjectPath,
        interfaz: &str,
        metodo: &str,
        args: &(impl serde::Serialize + DynamicType),
    ) -> Result<T>
    where
        T: for<'d> serde::Deserialize<'d> + Type,
    {
        Proxy::new(con, SERVICIO, ruta, format!("org.freedesktop.{interfaz}"))?.call(metodo, args)
    }

    /// Una sesión y la colección de siempre, si está abierta.
    fn abrir(con: &Connection) -> Result<Option<(OwnedObjectPath, OwnedObjectPath)>> {
        let servicio = OwnedObjectPath::try_from("/org/freedesktop/secrets")?;
        let coleccion: OwnedObjectPath =
            llamar(con, &servicio, "Secret.Service", "ReadAlias", &("default",))?;
        if coleccion.as_str() == NADA {
            return Ok(None);
        }
        let de = ("org.freedesktop.Secret.Collection", "Locked");
        let bloqueada: OwnedValue = llamar(con, &coleccion, "DBus.Properties", "Get", &de)?;
        if bool::try_from(bloqueada)? {
            return Ok(None); // desbloquearla abre un diálogo
        }
        let sin_cifrar = ("plain", Value::from(""));
        let (_, sesion): (OwnedValue, _) =
            llamar(con, &servicio, "Secret.Service", "OpenSession", &sin_cifrar)?;
        Ok(Some((sesion, coleccion)))
    }

    fn atributos(nombre: &str) -> HashMap<&str, &str> {
        HashMap::from([("application", APP), ("account", nombre)])
    }

    pub fn leer_en(con: &Connection, nombre: &str) -> Result<Apunte> {
        let Some((sesion, coleccion)) = abrir(con)? else { return Ok(Apunte::NoSeSabe) };
        let buscado = (atributos(nombre),);
        let halladas: Vec<OwnedObjectPath> =
            llamar(con, &coleccion, "Secret.Collection", "SearchItems", &buscado)?;
        let Some(entrada) = halladas.first() else { return Ok(Apunte::NoHay) };
        let (_, _, valor, _): (OwnedObjectPath, Vec<u8>, Vec<u8>, String) =
            llamar(con, entrada, "Secret.Item", "GetSecret", &(sesion,))?;
        Ok(Apunte::Hay(String::from_utf8_lossy(&valor).into_owned()))
    }

    pub fn escribir_en(con: &Connection, nombre: &str, renglon: &str) -> Result<bool> {
        let Some((sesion, coleccion)) = abrir(con)? else { return Ok(false) };
        let propiedades = HashMap::from([
            ("org.freedesktop.Secret.Item.Label", Value::from(APP)),
            ("org.freedesktop.Secret.Item.Attributes", Value::from(atributos(nombre))),
        ]);
        let valor = (sesion, Vec::<u8>::new(), renglon.as_bytes(), "text/plain");
        let (entrada, _pregunta): (OwnedObjectPath, OwnedObjectPath) =
            llamar(con, &coleccion, "Secret.Collection", "CreateItem", &(propiedades, valor, true))?;
        // Sin entrada, falta contestar una pregunta: no se hace.
        Ok(entrada.as_str() != NADA)
    }
}

#[cfg(windows)]
mod sistema {
    use std::collections::HashMap;

    use keyring_core::api::CredentialStoreApi;
    use keyring_core::{Entry, Error, Result};
    use monali_nucleo::testigo::Apunte;
    use windows_native_keyring_store::Store;

    fn entrada(nombre: &str) -> Result<Entry> {
        // `Local`: que no se vaya a otras computadoras de la misma organización.
        Store::new()?.build(super::APP, nombre, Some(&HashMap::from([("persistence", "Local")])))
    }

    pub fn leer(nombre: &str) -> Apunte {
        match entrada(nombre).and_then(|e| e.get_secret()) {
            Ok(valor) => Apunte::Hay(String::from_utf8_lossy(&valor).into_owned()),
            Err(Error::NoEntry) => Apunte::NoHay,
            Err(_) => Apunte::NoSeSabe,
        }
    }

    pub fn escribir(nombre: &str, renglon: &str) -> bool {
        entrada(nombre).and_then(|e| e.set_secret(renglon.as_bytes())).is_ok()
    }
}

#[cfg(target_os = "macos")]
mod sistema {
    use monali_nucleo::testigo::Apunte;
    use security_framework::os::macos::keychain::SecKeychain;
    use security_framework::passwords::{PasswordOptions, generic_password, set_generic_password};

    /// `errSecItemNotFound`.
    const NO_HAY: i32 = -25300;

    pub fn leer(nombre: &str) -> Apunte {
        // Mientras vive, macOS contesta con un error en vez de preguntarle a la persona.
        let Ok(_sin_dialogos) = SecKeychain::disable_user_interaction() else { return Apunte::NoSeSabe };
        match generic_password(PasswordOptions::new_generic_password(super::APP, nombre)) {
            Ok(valor) => Apunte::Hay(String::from_utf8_lossy(&valor).into_owned()),
            Err(e) if e.code() == NO_HAY => Apunte::NoHay,
            Err(_) => Apunte::NoSeSabe,
        }
    }

    pub fn escribir(nombre: &str, renglon: &str) -> bool {
        let Ok(_sin_dialogos) = SecKeychain::disable_user_interaction() else { return false };
        set_generic_password(super::APP, nombre, renglon.as_bytes()).is_ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn un_llavero_que_no_contesta_no_detiene_la_ventana() {
        let llavero = Llavero::nuevo();
        assert_eq!(llavero.a_tiempo(|| 7), Some(7));
        let (_soltar, atorado) = mpsc::channel::<()>();
        let antes = std::time::Instant::now();
        assert!(llavero.a_tiempo(move || atorado.recv()).is_none());
        assert!(antes.elapsed() < ESPERA * 2);
    }
}

/// Contra un Secret Service de mentira, conectado directo: el de este equipo no se toca.
#[cfg(all(test, target_os = "linux"))]
mod con_uno_de_mentira {
    use std::collections::HashMap;
    use std::os::unix::net::UnixStream;
    use std::sync::{Arc, Mutex};

    use zbus::blocking::Connection;
    use zbus::blocking::connection::Builder;
    use zbus::zvariant::{OwnedObjectPath, OwnedValue, Value};

    use super::sistema::{escribir_en, leer_en};
    use super::*;

    const COLECCION: &str = "/org/freedesktop/secrets/collection/login";
    const ENTRADA: &str = "/org/freedesktop/secrets/collection/login/1";

    type Secreto = (OwnedObjectPath, Vec<u8>, Vec<u8>, String);

    #[derive(Default)]
    struct Estado {
        sin_coleccion: bool,
        bloqueada: bool,
        pregunta: bool,
        entrada: Option<(HashMap<String, String>, Vec<u8>)>,
        etiqueta: String,
    }
    type Comun = Arc<Mutex<Estado>>;

    fn ruta(r: &str) -> OwnedObjectPath {
        r.try_into().unwrap()
    }

    struct Servicio(Comun);

    #[zbus::interface(name = "org.freedesktop.Secret.Service")]
    impl Servicio {
        fn open_session(&self, algoritmo: &str, _entrada: Value<'_>) -> (OwnedValue, OwnedObjectPath) {
            assert_eq!(algoritmo, "plain");
            (Value::from("").try_into().unwrap(), ruta("/org/freedesktop/secrets/session/1"))
        }

        fn read_alias(&self, nombre: &str) -> OwnedObjectPath {
            assert_eq!(nombre, "default");
            ruta(if self.0.lock().unwrap().sin_coleccion { "/" } else { COLECCION })
        }
    }

    struct Coleccion(Comun);

    #[zbus::interface(name = "org.freedesktop.Secret.Collection")]
    impl Coleccion {
        fn search_items(&self, buscado: HashMap<String, String>) -> Vec<OwnedObjectPath> {
            let e = self.0.lock().unwrap();
            e.entrada.iter().filter(|(a, _)| *a == buscado).map(|_| ruta(ENTRADA)).collect()
        }

        fn create_item(
            &self,
            mut propiedades: HashMap<String, OwnedValue>,
            secreto: Secreto,
            reemplazar: bool,
        ) -> (OwnedObjectPath, OwnedObjectPath) {
            let mut e = self.0.lock().unwrap();
            if e.pregunta {
                return (ruta("/"), ruta("/org/freedesktop/secrets/prompt/1"));
            }
            assert!(reemplazar);
            let mut quitar =
                |n: &str| propiedades.remove(&format!("org.freedesktop.Secret.Item.{n}")).unwrap();
            e.etiqueta = quitar("Label").try_into().unwrap();
            e.entrada = Some((quitar("Attributes").try_into().unwrap(), secreto.2));
            (ruta(ENTRADA), ruta("/"))
        }

        #[zbus(property)]
        fn locked(&self) -> bool {
            self.0.lock().unwrap().bloqueada
        }
    }

    struct Entrada(Comun);

    #[zbus::interface(name = "org.freedesktop.Secret.Item")]
    impl Entrada {
        fn get_secret(&self, sesion: OwnedObjectPath) -> Secreto {
            (sesion, vec![], self.0.lock().unwrap().entrada.clone().unwrap().1, "text/plain".into())
        }
    }

    fn conectados() -> (Connection, Connection, Comun) {
        let estado = Comun::default();
        let (aqui, alla) = UnixStream::pair().unwrap();
        let comun = Arc::clone(&estado);
        let servidor = std::thread::spawn(move || {
            let (s, c, e) = (Servicio(comun.clone()), Coleccion(comun.clone()), Entrada(comun));
            Builder::async_io_unix_stream(alla)
                .server(zbus::Guid::generate())
                .unwrap()
                .p2p()
                .serve_at("/org/freedesktop/secrets", s)
                .and_then(|b| b.serve_at(COLECCION, c))
                .and_then(|b| b.serve_at(ENTRADA, e))
                .and_then(Builder::build)
                .unwrap()
        });
        let cliente = Builder::async_io_unix_stream(aqui).p2p().build().unwrap();
        (cliente, servidor.join().unwrap(), estado)
    }

    #[test]
    fn guarda_una_entrada_por_cuenta_y_la_lee() {
        let (con, _servidor, estado) = conectados();
        assert!(matches!(leer_en(&con, "abc").unwrap(), Apunte::NoHay));
        assert!(escribir_en(&con, "abc", "1 aa bb\n").unwrap());
        assert!(escribir_en(&con, "abc", "2 cc dd\n").unwrap());
        assert!(matches!(leer_en(&con, "abc").unwrap(), Apunte::Hay(r) if r == "2 cc dd\n"));
        assert!(matches!(leer_en(&con, "otra").unwrap(), Apunte::NoHay));
        let e = estado.lock().unwrap();
        let atributos = &e.entrada.as_ref().unwrap().0;
        assert_eq!((e.etiqueta.as_str(), atributos.len()), ("Monali Lite", 2));
        assert_eq!((&atributos["application"][..], &atributos["account"][..]), ("Monali Lite", "abc"));
    }

    #[test]
    fn si_habria_que_preguntarle_algo_a_la_persona_es_como_si_no_contestara() {
        let (con, _servidor, estado) = conectados();
        estado.lock().unwrap().pregunta = true;
        assert!(!escribir_en(&con, "abc", "1 aa bb\n").unwrap());
        for poner in [|e: &mut Estado| e.bloqueada = true, |e: &mut Estado| e.sin_coleccion = true] {
            poner(&mut estado.lock().unwrap());
            assert!(matches!(leer_en(&con, "abc").unwrap(), Apunte::NoSeSabe));
            assert!(!escribir_en(&con, "abc", "1 aa bb\n").unwrap());
        }
    }
}
