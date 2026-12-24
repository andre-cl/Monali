//! Bloquea antes de que la computadora se suspenda, donde el sistema lo avisa.
//!
//! Linux: systemd-logind lo avisa por D-Bus, que es una conexión local, y espera unos segundos a que se
//! guarde lo escrito. En Windows y macOS pedir el aviso exige código `unsafe`: ahí, y si no hay logind,
//! `App::revisar_tiempo` lo nota al volver y bloquea en ese momento.

#[cfg(not(target_os = "linux"))]
pub fn vigilar(_: slint::Weak<crate::Ventana>) {}

#[cfg(target_os = "linux")]
pub fn vigilar(ventana: slint::Weak<crate::Ventana>) {
    std::thread::spawn(move || {
        // Sin logind no hay a quién preguntarle; no es un error que la persona pueda arreglar.
        let _ = escuchar(&ventana);
    });
}

#[cfg(target_os = "linux")]
fn escuchar(ventana: &slint::Weak<crate::Ventana>) -> zbus::Result<()> {
    use std::sync::mpsc;
    use std::time::Duration;

    use slint::ComponentHandle;
    use zbus::blocking::{Connection, Proxy};
    use zbus::zvariant::OwnedFd;

    let sistema = Connection::system()?;
    let logind = Proxy::new(
        &sistema,
        "org.freedesktop.login1",
        "/org/freedesktop/login1",
        "org.freedesktop.login1.Manager",
    )?;
    let avisos = logind.receive_signal("PrepareForSleep")?;
    // Mientras este archivo siga abierto, logind espera (5 segundos, de fábrica) antes de suspender.
    let frenar = || -> Option<OwnedFd> {
        logind.call("Inhibit", &("sleep", "Monali Lite", "Guardar y bloquear", "delay")).ok()
    };
    let mut freno = frenar();
    for aviso in avisos {
        if !aviso.body().deserialize::<bool>()? {
            freno = frenar(); // ya despertó
            continue;
        }
        let (listo, espera) = mpsc::channel();
        let pedido = ventana.upgrade_in_event_loop(move |v| {
            v.global::<crate::Acciones>().invoke_suspender();
            let _ = listo.send(());
        });
        if pedido.is_err() {
            break; // la ventana ya se cerró
        }
        let _ = espera.recv_timeout(Duration::from_secs(4));
        drop(freno.take());
    }
    Ok(())
}
