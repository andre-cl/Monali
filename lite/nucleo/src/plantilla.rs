//! Plantillas de nota y la revisión de una nota contra la suya, igual que `check_note` en
//! `backend/apps/records/client.py` y `checkNote` en `frontend/src/records/client.ts`
//! (`spec/record-client-vectors.json`).

use jiff::civil::Date;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Number, Value};

/// Una versión de una plantilla. Lo que Lite no conoce queda en `extra` y se conserva.
#[derive(Clone, Serialize, Deserialize)]
pub struct Plantilla {
    pub clave: String,
    /// Un texto, o uno por idioma.
    pub nombre: Value,
    pub campos: Vec<Campo>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Tipo {
    TextoEnriquecido,
    TextoCorto,
    Escala,
    SiNo,
    Seleccion,
    Fecha,
    Numero,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Campo {
    pub id: String,
    pub tipo: Tipo,
    pub etiqueta: Value,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub obligatorio: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub opciones: Option<Vec<Opcion>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub min: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub alerta: Option<Alerta>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Opcion {
    pub valor: String,
    pub etiqueta: Value,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Alerta {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub igual: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub al_menos: Option<Number>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub a_lo_mas: Option<Number>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

fn vacio(v: &Value) -> bool {
    v.is_null() || v.as_str().is_some_and(|s| s.trim().is_empty())
}

/// AAAA-MM-DD y que exista en el calendario.
fn es_fecha(s: &str) -> bool {
    let forma = |(i, c): (usize, u8)| if i == 4 || i == 7 { c == b'-' } else { c.is_ascii_digit() };
    s.len() == 10 && s.bytes().enumerate().all(forma) && s.parse::<Date>().is_ok()
}

impl Campo {
    fn acepta(&self, v: &Value) -> bool {
        match self.tipo {
            Tipo::TextoEnriquecido | Tipo::TextoCorto => v.is_string(),
            Tipo::SiNo => v.is_boolean(),
            Tipo::Seleccion => self.opciones.iter().flatten().any(|o| *v == *o.valor),
            Tipo::Escala => {
                v.as_i64().is_some_and(|n| (self.min.unwrap_or(0)..=self.max.unwrap_or(0)).contains(&n))
            }
            Tipo::Numero => v.is_number(),
            Tipo::Fecha => v.as_str().is_some_and(es_fecha),
        }
    }

    fn alerta(&self, v: &Value) -> bool {
        let Some(regla) = &self.alerta else { return false };
        if let Some(igual) = &regla.igual {
            return v == igual;
        }
        let limite = |n: &Option<Number>| n.as_ref().and_then(Number::as_f64);
        v.as_f64().is_some_and(|n| {
            limite(&regla.al_menos).is_some_and(|m| n >= m) || limite(&regla.a_lo_mas).is_some_and(|m| n <= m)
        })
    }
}

impl Plantilla {
    /// Los campos con alerta, en el orden de la plantilla; o el id del primer campo que no está en
    /// ella, tiene un valor inválido o falta. En un borrador (`completa = false`) pueden faltar.
    pub fn revisar<'a>(
        &'a self,
        valores: &'a Map<String, Value>,
        completa: bool,
    ) -> Result<Vec<&'a str>, &'a str> {
        let ajeno = |id: &&String| !self.campos.iter().any(|c| c.id == **id);
        if let Some(id) = valores.keys().filter(ajeno).min() {
            return Err(id);
        }
        let mut alertas = Vec::new();
        for campo in &self.campos {
            match valores.get(&campo.id).filter(|v| !vacio(v)) {
                None if completa && campo.obligatorio == Some(true) => return Err(&campo.id),
                None => {}
                Some(v) if !campo.acepta(v) => return Err(&campo.id),
                Some(v) if campo.alerta(v) => alertas.push(campo.id.as_str()),
                Some(_) => {}
            }
        }
        Ok(alertas)
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::pruebas::{expediente, lista};

    #[test]
    fn revisa_igual_que_python_y_typescript() {
        let v = &expediente()["check_note"];
        let plantilla: Plantilla = serde_json::from_value(v["definition"].clone()).unwrap();
        assert_eq!(serde_json::to_value(&plantilla).unwrap(), v["definition"]);
        for caso in lista(&v["cases"]) {
            let valores = caso["values"].as_object().unwrap();
            match plantilla.revisar(valores, caso["complete"].as_bool().unwrap()) {
                Ok(alertas) => assert_eq!(json!(alertas), caso["alerts"], "{valores:?}"),
                Err(campo) => assert_eq!(campo, caso["error"], "{valores:?}"),
            }
        }
    }

    #[test]
    fn los_bordes_de_cada_tipo() {
        let campo = |tipo: Value, extra: Value| {
            let mut c = json!({ "id": "x", "tipo": tipo, "etiqueta": "X" });
            c.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
            let campos = json!({ "clave": "t", "nombre": "T", "campos": [c] });
            serde_json::from_value::<Plantilla>(campos).unwrap()
        };
        for (tipo, extra, valor, esperado) in [
            ("texto_corto", json!({}), json!(1), Err("x")),
            ("fecha", json!({}), json!("2026-02-29"), Err("x")),
            ("fecha", json!({}), json!("2024-02-29"), Ok(vec![])),
            ("fecha", json!({}), json!("20240229"), Err("x")),
            ("fecha", json!({}), json!(20240229), Err("x")),
            ("numero", json!({}), json!("1"), Err("x")),
            ("numero", json!({ "alerta": { "al_menos": 2.5 } }), json!(2.4), Ok(vec![])),
            ("numero", json!({ "alerta": { "al_menos": 2.5 } }), json!(2.5), Ok(vec!["x"])),
            ("numero", json!({ "alerta": {} }), json!(1), Ok(vec![])),
            ("escala", json!({ "min": 1, "max": 5 }), json!(0), Err("x")),
            ("escala", json!({ "min": 1, "max": 5 }), json!(5), Ok(vec![])),
            ("escala", json!({}), json!(1), Err("x")),
            ("seleccion", json!({}), json!("a"), Err("x")),
        ] {
            let valores = Map::from_iter([("x".to_owned(), valor)]);
            assert_eq!(campo(json!(tipo), extra).revisar(&valores, true), esperado, "{tipo} {valores:?}");
        }
    }
}
