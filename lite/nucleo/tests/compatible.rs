//! El PDF y el Markdown salen igual que en Monali. `muestras/` lo escribió el frontend
//! (`construir(muestra(…))`, `construirRecibo(…)` y `arbol(…)`) con datos sintéticos.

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
    // Con MONALI_PDF_SALIDA los deja ahí. `make lite-pdf` los compara con backend/tests/pdf/referencias.
    let salida = std::env::var("MONALI_PDF_SALIDA");
    let mut casos = vec![
        ("nota".to_owned(), pdf::Plantilla::Nota, muestra("nota")),
        ("expediente".to_owned(), pdf::Plantilla::Expediente, muestra("expediente")),
    ];
    for caso in muestra("recibo")["casos"].as_array().unwrap() {
        let nombre = caso["nombre"].as_str().unwrap().to_owned();
        casos.push((nombre, pdf::Plantilla::Recibo, caso["datos"].clone()));
    }
    assert_eq!(casos.len(), 6);
    for (nombre, plantilla, datos) in casos {
        let bytes = pdf::crear(plantilla, &datos).unwrap();
        assert!(bytes.starts_with(b"%PDF"));
        if let Ok(dir) = &salida {
            std::fs::write(format!("{dir}/{nombre}.pdf"), bytes).unwrap();
        }
    }
}
