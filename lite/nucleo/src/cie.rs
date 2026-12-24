//! Los catálogos de diagnósticos. La CIE-11 en español va dentro del programa, tal como la publica la OMS
//! (`content/cie/`, CC BY-ND 3.0 IGO); su licencia pide guardar juntos la clave, el título y la URI. La CIE-10
//! no se puede incluir: cada quien la importa desde un CSV. Las reglas son las de `apps/country_mx/cie.py` y
//! `monali_importar_cie`.

use std::collections::BTreeSet;
use std::io::{Cursor, Read};
use std::sync::OnceLock;

use csv::{ReaderBuilder, StringRecord};
use serde::{Deserialize, Serialize};

use crate::base::{Boveda, simple};
use crate::bitacora::Accion;
use crate::{Error, Resultado};

const OMS: &[u8] = include_bytes!("../../../content/cie/SimpleTabulation-ICD-11-MMS-es-2026-01.zip");

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Edicion {
    Cie11,
    Cie10,
}

/// Una clave del catálogo, y también lo que se guarda en el expediente, con los nombres de Monali.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Diagnostico {
    pub codigo: String,
    pub descripcion: String,
    /// Los más viejos de Monali no la traen.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub version: Option<Edicion>,
    /// Vacía en la CIE-10.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub uri: String,
}

/// Cada clave, precedida de su título listo para buscar.
pub struct Catalogo(Vec<(String, Diagnostico)>);

impl Catalogo {
    pub fn nuevo(mut claves: Vec<Diagnostico>) -> Self {
        claves.sort_by(|a, b| a.codigo.cmp(&b.codigo));
        Self(claves.into_iter().map(|d| (simple(&d.descripcion), d)).collect())
    }

    /// La incluida. Se lee la primera vez que hace falta.
    pub fn cie11() -> &'static Self {
        static LEIDA: OnceLock<Catalogo> = OnceLock::new();
        LEIDA.get_or_init(|| Self::nuevo(leer_oms(OMS).expect("la CIE-11 incluida se lee: hay una prueba")))
    }

    pub fn total(&self) -> usize {
        self.0.len()
    }

    /// Las que empiezan con esa clave o llevan eso en el título, sin importar acentos.
    pub fn buscar(&self, texto: &str, limite: usize) -> Vec<&Diagnostico> {
        let (clave, titulo) = (texto.trim().to_uppercase(), simple(texto.trim()));
        let coincide = |(s, d): &&(String, Diagnostico)| d.codigo.starts_with(&clave) || s.contains(&titulo);
        self.0.iter().filter(coincide).map(|(_, d)| d).take(limite).collect()
    }
}

fn texto_utf8(datos: &[u8]) -> Option<&str> {
    Some(std::str::from_utf8(datos).ok()?.trim_start_matches('\u{feff}'))
}

/// La «Simple Tabulation» de la OMS: solo categorías con clave y título, sin los códigos de extensión
/// (capítulo X), que no son diagnósticos. `None` si no lo es.
fn leer_oms(zip: &[u8]) -> Option<Vec<Diagnostico>> {
    let mut zip = zip::ZipArchive::new(Cursor::new(zip)).ok()?;
    let mut datos = vec![];
    zip.by_name("SimpleTabulation-ICD-11-MMS-es.txt").ok()?.read_to_end(&mut datos).ok()?;
    let mut filas =
        ReaderBuilder::new().delimiter(b'\t').flexible(true).from_reader(texto_utf8(&datos)?.as_bytes());
    let titulos = filas.headers().ok()?.clone();
    let lugar = |titulo: &str| titulos.iter().position(|t| t == titulo);
    let (codigo, titulo, uri, capitulo) =
        (lugar("Code")?, lugar("Title")?, lugar("Linearization URI")?, lugar("ChapterNo")?);
    let mut claves = vec![];
    for fila in filas.records() {
        let fila = fila.ok()?;
        let de = |i: usize| fila.get(i).unwrap_or_default().trim();
        // La OMS marca la profundidad con «- » al inicio del título.
        let descripcion = de(titulo).trim_start_matches("- ");
        if !de(codigo).is_empty() && !descripcion.is_empty() && de(capitulo) != "X" {
            claves.push(Diagnostico {
                codigo: de(codigo).to_uppercase(),
                descripcion: descripcion.into(),
                version: Some(Edicion::Cie11),
                uri: de(uri).into(),
            });
        }
    }
    Some(claves)
}

/// La CIE-10 de un CSV en UTF-8 con las columnas `clave` y `descripcion`. Si una fila está mal no se importa
/// nada: `Error::Cie` dice en qué línea.
pub fn leer_csv(datos: &[u8]) -> Resultado<Vec<Diagnostico>> {
    let columnas = || Error::Cie(0);
    let texto = texto_utf8(datos).ok_or_else(columnas)?;
    let mut filas = ReaderBuilder::new().flexible(true).from_reader(texto.as_bytes());
    let titulos = filas.headers().map_err(|_| columnas())?.clone();
    let lugar = |titulo: &str| titulos.iter().position(|t| simple(t.trim()) == titulo);
    let (clave, titulo) = (lugar("clave").ok_or_else(columnas)?, lugar("descripcion").ok_or_else(columnas)?);
    let (mut claves, mut vistas, mut fila) = (vec![], BTreeSet::new(), StringRecord::new());
    while filas.read_record(&mut fila).map_err(|_| columnas())? {
        let de = |i: usize| fila.get(i).unwrap_or_default().trim();
        let (codigo, descripcion) = (de(clave).to_uppercase(), de(titulo).to_owned());
        let medida = |t: &str, tope| (1..=tope).contains(&t.chars().count());
        if !medida(&codigo, 20) || !medida(&descripcion, 500) || !vistas.insert(codigo.clone()) {
            return Err(Error::Cie(fila.position().map_or(1, |p| p.line())));
        }
        claves.push(Diagnostico { codigo, descripcion, version: Some(Edicion::Cie10), uri: String::new() });
    }
    if claves.is_empty() { Err(columnas()) } else { Ok(claves) }
}

/// Dónde queda la CIE-10 importada: en un sobre, junto a las preferencias.
const CIE10: &str = "cie10";

impl Boveda {
    /// La CIE-10 importada, o un catálogo vacío.
    pub fn cie10(&self) -> Resultado<Catalogo> {
        Ok(Catalogo::nuevo(self.leer(CIE10)?.unwrap_or_default()))
    }

    /// Reemplaza la CIE-10 por la de un CSV. Lo ya escrito en los expedientes no cambia. Dice cuántas claves son.
    pub fn importar_cie10(&self, csv: &[u8]) -> Resultado<usize> {
        let claves = leer_csv(csv)?;
        self.juntos(|| {
            self.guardar(CIE10, &claves)?;
            self.registrar(Accion::Cie10, "", &[("claves", claves.len() as i64)])
        })?;
        Ok(claves.len())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn la_cie_11_incluida_trae_clave_titulo_y_uri() {
        let cie = Catalogo::cie11();
        assert_eq!(cie.total(), 17_867, "las mismas que carga Monali");
        assert!(cie.0.iter().all(|(_, d)| d.uri.starts_with("http://id.who.int/icd/release/11/mms/")
            && !d.descripcion.starts_with("- ")
            && !d.codigo.starts_with('X')));
        let gad = cie.buscar("6b00", 8);
        assert_eq!((gad.len(), gad[0].descripcion.as_str()), (1, "Trastorno de ansiedad generalizada"));
        assert_eq!(gad[0].uri, "http://id.who.int/icd/release/11/mms/1712535455");
        let por_titulo = cie.buscar(" ANSIEDÁD generalizada", 8);
        assert!(por_titulo.contains(&gad[0]), "sin importar acentos ni mayúsculas");
        assert_eq!(cie.buscar("a", 8).len(), 8);
        assert!(cie.buscar("nada se llama así", 8).is_empty());
    }

    #[test]
    fn un_diagnostico_se_guarda_con_los_nombres_de_monali() {
        let json = serde_json::to_value(Catalogo::cie11().buscar("6B00", 1)[0]).unwrap();
        let esperado = serde_json::json!({
            "codigo": "6B00", "descripcion": "Trastorno de ansiedad generalizada", "version": "cie11",
            "uri": "http://id.who.int/icd/release/11/mms/1712535455",
        });
        assert_eq!(json, esperado);
        let viejo = serde_json::from_str::<Diagnostico>(r#"{"codigo":"F41.1","descripcion":"Ansiedad"}"#);
        assert_eq!(viejo.unwrap().version, None);
    }

    #[test]
    fn lo_que_no_es_la_tabulacion_de_la_oms_no_se_lee() {
        assert!(leer_oms(b"no es un zip").is_none());
    }

    #[test]
    fn la_cie_10_se_lee_de_un_csv_o_dice_que_linea_esta_mal() {
        let csv =
            "\u{feff}clave,descripcion,otra\r\n f41.1 ,\"Ansiedad, sintética\",x\r\nA00,Cólera sintético\r\n";
        let claves = leer_csv(csv.as_bytes()).unwrap();
        assert_eq!(
            (claves[0].codigo.as_str(), claves[0].descripcion.as_str()),
            ("F41.1", "Ansiedad, sintética")
        );
        assert_eq!((claves.len(), claves[1].version, claves[1].uri.as_str()), (2, Some(Edicion::Cie10), ""));
        let larga = format!("clave,descripcion\nA00,{}\n", "x".repeat(501));
        for (malo, linea) in [
            ("", 0),
            ("clave,descripcion\n", 0),
            ("clave;descripcion\nA00;Cólera\n", 0),
            ("codigo,titulo\nA00,Cólera\n", 0),
            ("clave,descripcion\nA00,Cólera\n,Sin clave\n", 3),
            ("clave,descripcion\nA00\n", 2),
            ("clave,descripcion\nA00,Uno\na00,Otra vez\n", 3),
            (&larga, 2),
        ] {
            assert!(matches!(leer_csv(malo.as_bytes()), Err(Error::Cie(l)) if l == linea), "{malo:.40}");
        }
        assert!(matches!(leer_csv(b"clave,descripcion\nA00,C\xf3lera\n"), Err(Error::Cie(0))), "no es UTF-8");
    }

    #[test]
    fn importar_reemplaza_y_un_csv_malo_no_cambia_nada() {
        let dir = tempfile::tempdir().unwrap();
        let b = crate::pruebas::crear(dir.path()).unwrap();
        assert_eq!(b.cie10().unwrap().total(), 0);
        assert_eq!(b.importar_cie10(b"clave,descripcion\nB00,Dos\nA00,Uno\n").unwrap(), 2);
        assert!(b.importar_cie10(b"clave,descripcion\nA00,\n").is_err());
        let claves: Vec<_> = b.cie10().unwrap().buscar("", 9).iter().map(|d| d.codigo.clone()).collect();
        assert_eq!(claves, ["A00", "B00"]);
        b.importar_cie10(b"clave,descripcion\nC00,Tres\n").unwrap();
        assert_eq!(b.cie10().unwrap().buscar("tres", 9).len(), 1);
        assert_eq!(b.cie10().unwrap().total(), 1);
    }
}
