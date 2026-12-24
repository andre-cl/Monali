//! Tipo de un archivo por su contenido, no por su extensión. Espejo de `backend/apps/records/filetype.py`;
//! `spec/filetype-vectors.json` comprueba que coinciden.

use crate::{Error, Resultado};

/// Antes de `%PDF-` puede haber basura, dentro del primer kilobyte.
const CABEZA: usize = 1024;

/// Tipo, y las extensiones que le van. La primera es la que se agrega si falta.
const DOCUMENTOS: [(&str, &[&str]); 3] =
    [("application/pdf", &[".pdf"]), ("image/jpeg", &[".jpg", ".jpeg"]), ("image/png", &[".png"])];
/// El de las sesiones que graba Monali: Lite no lo agrega, pero sabe entregarlo.
const AUDIO: [(&str, &[&str]); 5] = [
    ("audio/webm", &[".webm"]),
    ("audio/ogg", &[".ogg", ".oga", ".opus"]),
    ("audio/mpeg", &[".mp3"]),
    ("audio/wav", &[".wav"]),
    ("audio/mp4", &[".m4a", ".mp4"]),
];

fn documento(datos: &[u8]) -> Option<&'static str> {
    let cabeza = &datos[..datos.len().min(CABEZA)];
    match cabeza {
        _ if cabeza.windows(5).any(|v| v == b"%PDF-") => Some("application/pdf"),
        [0xff, 0xd8, 0xff, ..] => Some("image/jpeg"),
        [0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n', ..] => Some("image/png"),
        _ => None,
    }
}

fn audio(datos: &[u8]) -> Option<&'static str> {
    match datos {
        [_, _, _, _, b'f', b't', b'y', b'p', ..] => Some("audio/mp4"),
        [b'R', b'I', b'F', b'F', _, _, _, _, b'W', b'A', b'V', b'E', ..] => Some("audio/wav"),
        [0x1a, 0x45, 0xdf, 0xa3, ..] => Some("audio/webm"),
        [b'O', b'g', b'g', b'S', ..] => Some("audio/ogg"),
        [b'I', b'D', b'3', ..] => Some("audio/mpeg"),
        _ => None,
    }
}

fn extensiones(tipo: &str) -> &'static [&'static str] {
    DOCUMENTOS.iter().chain(&AUDIO).find(|(t, _)| *t == tipo).map_or(&[], |(_, e)| e)
}

fn va(nombre: &str, tipo: &str) -> bool {
    let nombre = nombre.to_lowercase();
    extensiones(tipo).iter().any(|e| nombre.ends_with(e))
}

/// El tipo de un documento que se quiere agregar, si se admite y su extensión le va.
pub(crate) fn revisar(nombre: &str, datos: &[u8]) -> Resultado<&'static str> {
    con_extension(nombre, documento(datos))
}

fn con_extension(nombre: &str, tipo: Option<&'static str>) -> Resultado<&'static str> {
    let tipo = tipo.ok_or(Error::Dato("tipo_no_permitido"))?;
    if va(nombre, tipo) { Ok(tipo) } else { Err(Error::Dato("extension_no_coincide")) }
}

/// El nombre con que se entrega un archivo: seguro en cualquier sistema, y con la extensión de lo que es de
/// verdad, aunque su nombre diga otra cosa.
pub(crate) fn para_entregar(nombre: &str, datos: &[u8]) -> Resultado<String> {
    let tipo = documento(datos).or_else(|| audio(datos)).ok_or(Error::Dato("tipo_no_permitido"))?;
    let limpio = seguro(nombre);
    Ok(if va(&limpio, tipo) { limpio } else { limpio + extensiones(tipo)[0] })
}

/// Un nombre de archivo sin carpetas, sin lo que Windows no admite y sin nada que cambie cómo se lee.
fn seguro(nombre: &str) -> String {
    /// Con la extensión más larga cabe en los 255 bytes que admiten Linux y macOS.
    const MAXIMO: usize = 200;
    let ultimo = nombre.rsplit(['/', '\\']).next().unwrap_or_default();
    // Los que cambian la dirección del texto hacen ver «fdp.exe» como «exe.pdf».
    let malo = |c: char| {
        c.is_control()
            || "<>:\"|?*".contains(c)
            || matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}')
    };
    let limpio: String = ultimo.chars().map(|c| if malo(c) { '_' } else { c }).collect();
    let limpio = limpio.trim_matches(['.', ' ']);
    let (base, extension) = match limpio.rfind('.') {
        Some(i) if limpio.len() - i <= 6 => limpio.split_at(i),
        _ => (limpio, ""),
    };
    let mut corto = base;
    while corto.len() > MAXIMO {
        corto = &corto[..corto.char_indices().next_back().map_or(0, |(i, _)| i)];
    }
    // Windows reserva estos nombres con cualquier extensión, también «con.algo.pdf».
    let raiz = corto.split('.').next().unwrap_or_default().trim_end().to_uppercase();
    let numerado = |r: &str| {
        let mut resto = r.strip_prefix("COM").or_else(|| r.strip_prefix("LPT")).unwrap_or_default().chars();
        matches!((resto.next(), resto.next()), (Some('0'..='9' | '¹' | '²' | '³'), None))
    };
    let reservado =
        matches!(&*raiz, "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$" | "CLOCK$") || numerado(&raiz);
    match corto {
        "" => format!("adjunto{extension}"),
        _ if reservado => format!("_{corto}{extension}"),
        _ => format!("{corto}{extension}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pruebas::{codigo, hex, lista, texto};

    #[test]
    fn los_mismos_tipos_que_monali() {
        let v = serde_json::from_str(include_str!("../../../spec/filetype-vectors.json")).unwrap();
        for caso in lista(&v) {
            let claves: Vec<_> = caso.as_object().unwrap().keys().map(String::as_str).collect();
            assert_eq!(claves, ["audio", "error", "head", "mime", "name"]);
            let (nombre, datos) = (texto(&caso["name"]), hex(&caso["head"]));
            let hallado = if caso["audio"].as_bool().unwrap() {
                con_extension(nombre, audio(&datos))
            } else {
                revisar(nombre, &datos)
            };
            assert_eq!(hallado.as_deref().ok(), caso["mime"].as_str(), "{nombre}");
            assert_eq!(codigo(hallado), caso["error"].as_str().unwrap_or_default(), "{nombre}");
        }
    }

    #[test]
    fn el_marcador_de_pdf_solo_cuenta_en_el_primer_kilobyte() {
        let con = |antes: usize| [&vec![b' '; antes][..], b"%PDF-1.7"].concat();
        assert_eq!(revisar("a.pdf", &con(1019)).unwrap(), "application/pdf");
        assert_eq!(codigo(revisar("a.pdf", &con(1020))), "tipo_no_permitido");
    }

    #[test]
    fn el_nombre_de_una_copia_sirve_en_cualquier_sistema() {
        const PDF: &[u8] = b"%PDF-1.7";
        for (nombre, esperado) in [
            ("Estudio de niña.pdf", "Estudio de niña.pdf"),
            ("ESTUDIO.PDF", "ESTUDIO.PDF"),
            ("../../etc/passwd", "passwd.pdf"),
            ("C:\\Windows\\sistema.pdf", "sistema.pdf"),
            ("/tmp/x/", "adjunto.pdf"),
            ("a<b>:\"|?*.pdf", "a_b______.pdf"),
            ("uno\ndos\0.pdf", "uno_dos_.pdf"),
            ("\u{202e}fdp.exe", "_fdp.exe.pdf"),
            ("foto.png", "foto.png.pdf"),
            ("..", "adjunto.pdf"),
            (".pdf", "pdf.pdf"),
            ("final. . ", "final.pdf"),
            ("CON.pdf", "_CON.pdf"),
            ("con.algo.pdf", "_con.algo.pdf"),
            ("nul", "_nul.pdf"),
            ("Lpt9.pdf", "_Lpt9.pdf"),
            ("com¹.pdf", "_com¹.pdf"),
            ("COM10.pdf", "COM10.pdf"),
            ("Consulta.pdf", "Consulta.pdf"),
        ] {
            assert_eq!(para_entregar(nombre, PDF).unwrap(), esperado, "{nombre:?}");
        }
        let largo = para_entregar(&format!("{}.pdf", "ñ".repeat(300)), PDF).unwrap();
        assert!(largo.len() <= 204 && largo.ends_with("ñ.pdf"));
        assert_eq!(para_entregar("sesion", b"OggS").unwrap(), "sesion.ogg");
        assert_eq!(codigo(para_entregar("a.pdf", b"MZ")), "tipo_no_permitido");
    }
}
