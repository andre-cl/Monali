//! Archivos que quedan completos o no quedan: se escriben aparte, se aseguran y se cambian de nombre.

use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::Resultado;

/// Cada momento en que un apagón dejaría los archivos distintos. No hace nada en el programa; las
/// pruebas copian ahí la carpeta, o fallan, y comprueban que la base sigue abriendo.
#[cfg(not(test))]
pub(crate) fn paso(_: &'static str) -> Resultado<()> {
    Ok(())
}
#[cfg(test)]
pub(crate) use crate::pruebas::paso;

/// Lo que el sistema tenga pendiente de `ruta` llega al disco.
pub(crate) fn asegurar(ruta: &Path) -> Resultado<()> {
    Ok(File::options().write(true).open(ruta)?.sync_all()?)
}

/// Reemplaza `a` de un solo golpe.
pub(crate) fn mover(de: &Path, a: &Path) -> Resultado<()> {
    fs::rename(de, a)?;
    // El cambio de nombre vive en la carpeta. Windows no deja asegurarla y algunas USB tampoco: ahí el
    // apagón puede dejar el nombre anterior, que también es un archivo completo.
    if let (true, Some(carpeta)) = (cfg!(unix), a.parent()) {
        let _ = File::open(carpeta).and_then(|c| c.sync_all());
    }
    Ok(())
}

pub(crate) fn escribir(ruta: &Path, datos: &[u8]) -> Resultado<()> {
    let nuevo = con_final(ruta, ".nuevo");
    let mut archivo = File::create(&nuevo)?;
    archivo.write_all(datos)?;
    archivo.sync_all()?;
    drop(archivo);
    paso("escribir: archivo aparte")?;
    mover(&nuevo, ruta)
}

/// Escribe un archivo en una carpeta de la persona. Si algo falla no deja nada a medias, y lo que hubiera con ese
/// nombre sigue como estaba.
pub(crate) fn entregar(ruta: &Path, datos: &[u8]) -> Resultado<()> {
    // Un nombre que no pueda ser de otro archivo suyo.
    let parcial = con_final(ruta, &format!(".{}", crate::llaves::uid()));
    let hecho = File::create_new(&parcial).map_err(Into::into).and_then(|mut archivo| {
        archivo.write_all(datos)?;
        paso("entregar: escrito")?;
        archivo.sync_all()?;
        drop(archivo);
        paso("entregar: archivo aparte")?;
        mover(&parcial, ruta)
    });
    if hecho.is_err() {
        let _ = borrar(&parcial); // si la USB ya no está, tampoco se puede borrar
    }
    hecho
}

/// Borra el archivo si está.
pub(crate) fn borrar(ruta: &Path) -> Resultado<()> {
    match fs::remove_file(ruta) {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// `ruta` con algo agregado al nombre.
pub(crate) fn con_final(ruta: &Path, fin: &str) -> PathBuf {
    let mut nombre = ruta.as_os_str().to_owned();
    nombre.push(fin);
    nombre.into()
}

#[cfg(unix)]
pub(crate) fn solo_mio(ruta: &Path, modo: u32) -> Resultado<()> {
    use std::os::unix::fs::PermissionsExt;
    Ok(fs::set_permissions(ruta, fs::Permissions::from_mode(modo))?)
}

#[cfg(not(unix))]
pub(crate) fn solo_mio(_: &Path, _: u32) -> Resultado<()> {
    Ok(()) // en Windows, %LOCALAPPDATA% ya es solo de la persona
}
