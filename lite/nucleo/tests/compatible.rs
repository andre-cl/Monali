//! El PDF y el Markdown salen igual que en Monali. `muestras/` lo escribió el frontend
//! (`construir(muestra(…))` y `arbol(…)`) con datos sintéticos.

use monali_nucleo::{markdown, pdf};
use serde_json::Value;

fn muestra(nombre: &str) -> Value {
    let ruta = format!("{}/tests/muestras/{nombre}.json", env!("CARGO_MANIFEST_DIR"));
    serde_json::from_str(&std::fs::read_to_string(ruta).unwrap()).unwrap()
}

#[test]
fn el_markdown_da_el_mismo_arbol() {
    let casos = muestra("markdown");
    for caso in casos.as_array().unwrap() {
        let md = caso["md"].as_str().unwrap();
        assert_eq!(serde_json::to_value(markdown::arbol(md)).unwrap(), caso["arbol"], "{md}");
    }
}

#[test]
fn las_plantillas_de_monali_compilan() {
    // Con MONALI_PDF_SALIDA los deja ahí, para compararlos con backend/tests/pdf/referencias.
    let salida = std::env::var("MONALI_PDF_SALIDA");
    for (nombre, plantilla) in [("nota", pdf::Plantilla::Nota), ("expediente", pdf::Plantilla::Expediente)] {
        let bytes = pdf::crear(plantilla, &muestra(nombre)).unwrap();
        assert!(bytes.starts_with(b"%PDF"));
        if let Ok(dir) = &salida {
            std::fs::write(format!("{dir}/{nombre}.pdf"), bytes).unwrap();
        }
    }
}
