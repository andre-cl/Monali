//! Plantillas de nota y la revisión de una nota contra la suya, igual que `check_note` en
//! `backend/apps/records/client.py` y `checkNote` en `frontend/src/records/client.ts`
//! (`spec/record-client-vectors.json`). Una plantilla se valida contra `spec/template-schema.json` y con las
//! reglas de `backend/apps/templates_engine/validation.py`.

use std::collections::BTreeSet;
use std::sync::LazyLock;

use jiff::civil::Date;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Number, Value};

use crate::{Error, Resultado};

const ESQUEMA: &str = include_str!("../../../spec/template-schema.json");
static REGLAS: LazyLock<Value> = LazyLock::new(|| serde_json::from_str(ESQUEMA).unwrap_or_default());
/// El mismo límite que en Monali.
const MAXIMO: usize = 64 * 1024;
const INVALIDA: Error = Error::Plantilla("plantilla_invalida", 0);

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

/// Sin contestar.
pub fn vacio(v: &Value) -> bool {
    v.is_null() || v.as_str().is_some_and(|s| s.trim().is_empty())
}

/// `[a-z][a-z0-9_]{0,39}`: la clave de una plantilla, y el id de un campo o de una opción.
pub(crate) fn es_identificador(s: &str) -> bool {
    let resto = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_';
    s.starts_with(|c: char| c.is_ascii_lowercase()) && s.len() <= 40 && s.bytes().all(resto)
}

/// `es` o `es-MX`.
fn es_idioma(s: &str) -> bool {
    let (idioma, region) = s.split_once('-').unwrap_or((s, "MX"));
    let dos = |s: &str, es: fn(&u8) -> bool| s.len() == 2 && s.as_bytes().iter().all(es);
    dos(idioma, u8::is_ascii_lowercase) && dos(region, u8::is_ascii_uppercase)
}

/// Los dos patrones del esquema. Con otro nada pasa: hay que agregarlo aquí.
fn sigue(patron: &str, s: &str) -> bool {
    match patron {
        "^[a-z][a-z0-9_]{0,39}$" => es_identificador(s),
        "^[a-z]{2}(-[A-Z]{2})?$" => es_idioma(s),
        _ => false,
    }
}

fn es_tipo(tipo: &Value, v: &Value) -> bool {
    match tipo.as_str().unwrap_or_default() {
        "object" => v.is_object(),
        "array" => v.is_array(),
        "string" => v.is_string(),
        "boolean" => v.is_boolean(),
        "integer" => v.is_i64() || v.is_u64(),
        "number" => v.is_number(),
        _ => false,
    }
}

/// Revisa `v` con las reglas de JSON Schema que usa `spec/template-schema.json`. Una prueba falla si el
/// esquema empieza a usar otra. El error es la regla que no cumple.
fn cumple(esquema: &Value, v: &Value) -> Result<(), &'static str> {
    let Some(reglas) = esquema.as_object() else { return Ok(()) };
    let de = |regla: &str| reglas.get(regla).unwrap_or(&Value::Null);
    let lista = |regla: &str| de(regla).as_array().map_or(&[][..], Vec::as_slice);
    if let Some(nombre) = de("$ref").as_str().and_then(|r| r.strip_prefix("#/$defs/")) {
        cumple(&REGLAS["$defs"][nombre], v)?;
    }
    let tipos = de("type");
    if !tipos.is_null() && !es_tipo(tipos, v) && !lista("type").iter().any(|t| es_tipo(t, v)) {
        return Err("type");
    }
    if reglas.contains_key("const") && de("const") != v
        || reglas.contains_key("enum") && !lista("enum").contains(v)
    {
        return Err("enum");
    }
    if let Some(s) = v.as_str() {
        if s.is_empty() && de("minLength").as_u64() > Some(0) {
            return Err("minLength");
        }
        if de("pattern").as_str().is_some_and(|p| !sigue(p, s)) {
            return Err("pattern");
        }
    }
    if let Some(elementos) = v.as_array() {
        if elementos.is_empty() && de("minItems").as_u64() > Some(0) {
            return Err("minItems");
        }
        elementos.iter().try_for_each(|e| cumple(de("items"), e))?;
    }
    if let Some(objeto) = v.as_object() {
        if objeto.is_empty() && de("minProperties").as_u64() > Some(0) {
            return Err("minProperties");
        }
        if lista("required").iter().filter_map(Value::as_str).any(|r| !objeto.contains_key(r)) {
            return Err("required");
        }
        for (clave, valor) in objeto {
            cumple(de("propertyNames"), &Value::from(clave.as_str()))?;
            let mut conocida = false;
            if let Some(propia) = de("properties").get(clave) {
                conocida = true;
                cumple(propia, valor)?;
            }
            for (patron, regla) in de("patternProperties").as_object().into_iter().flatten() {
                if sigue(patron, clave) {
                    conocida = true;
                    cumple(regla, valor)?;
                }
            }
            if !conocida && de("additionalProperties") == false {
                return Err("additionalProperties");
            }
        }
    }
    for regla in lista("allOf") {
        cumple(regla, v)?;
    }
    if reglas.contains_key("if") && cumple(de("if"), v).is_ok() {
        cumple(de("then"), v)?;
    }
    Ok(())
}

/// Sin repetidos. Los que faltan ya los señaló el esquema.
fn unicos<'a>(mut ids: impl Iterator<Item = &'a String>) -> bool {
    let mut vistos = BTreeSet::new();
    ids.all(|id| vistos.insert(id))
}

/// El texto en ese idioma; si no está, en español; si tampoco, el primero que haya.
pub fn en_idioma<'a>(texto: &'a Value, idioma: &str) -> &'a str {
    let de = |v: &'a Value| v.get(idioma).or_else(|| v.get("es")).or_else(|| v.as_object()?.values().next());
    texto.as_str().or_else(|| de(texto)?.as_str()).unwrap_or_default()
}

/// AAAA-MM-DD y que exista en el calendario.
fn es_fecha(s: &str) -> bool {
    let forma = |(i, c): (usize, u8)| if i == 4 || i == 7 { c == b'-' } else { c.is_ascii_digit() };
    s.len() == 10 && s.bytes().enumerate().all(forma) && s.parse::<Date>().is_ok()
}

impl Campo {
    /// Un texto, o uno por idioma; nulo si no trae.
    pub fn ayuda(&self) -> &Value {
        self.extra.get("ayuda").unwrap_or(&Value::Null)
    }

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
    /// Un texto, o uno por idioma; nulo si no trae.
    pub fn descripcion(&self) -> &Value {
        self.extra.get("descripcion").unwrap_or(&Value::Null)
    }

    /// De su YAML, ya validada.
    pub fn de_fuente(fuente: &str) -> Resultado<Self> {
        if fuente.len() > MAXIMO {
            return Err(INVALIDA);
        }
        // Primero a su propio valor: así una clave repetida es un error y no gana la última.
        let yaml: serde_yaml::Value = serde_yaml::from_str(fuente).map_err(|_| INVALIDA)?;
        let valor = serde_json::to_value(yaml).map_err(|_| INVALIDA)?;
        Self::validar(&valor)?;
        serde_json::from_value(valor).map_err(|_| INVALIDA)
    }

    /// Lo que se guarda y se comparte. Es JSON, que también es YAML: PyYAML leería como sí o no un `No` sin
    /// comillas, y `serde_yaml` lo escribe así.
    pub fn a_fuente(&self) -> Resultado<String> {
        serde_json::to_string_pretty(self).map_err(|_| INVALIDA)
    }

    fn validar(valor: &Value) -> Resultado<()> {
        let codigo = |regla| match regla {
            "minLength" | "minProperties" => "plantilla_texto",
            "minItems" => "plantilla_vacia",
            _ => "plantilla_invalida",
        };
        // Campo por campo, para decir cuál.
        for (i, campo) in valor["campos"].as_array().into_iter().flatten().enumerate() {
            cumple(&REGLAS["$defs"]["campo"], campo)
                .map_err(|r| Error::Plantilla(codigo(r), i as u32 + 1))?;
        }
        cumple(&REGLAS, valor).map_err(|r| Error::Plantilla(codigo(r), 0))?;
        let plantilla: Self = serde_json::from_value(valor.clone()).map_err(|_| INVALIDA)?;
        if !unicos(plantilla.campos.iter().map(|c| &c.id)) {
            return Err(Error::Plantilla("plantilla_repetida", 0));
        }
        for (i, c) in plantilla.campos.iter().enumerate() {
            let falla = |codigo| Err(Error::Plantilla(codigo, i as u32 + 1));
            if c.min.zip(c.max).is_some_and(|(min, max)| min >= max) {
                return falla("plantilla_rango");
            }
            let opciones = || c.opciones.iter().flatten().map(|o| &o.valor);
            if !unicos(opciones()) {
                return falla("plantilla_repetida");
            }
            let igual = c.alerta.as_ref().and_then(|a| a.igual.as_ref());
            if c.tipo == Tipo::Seleccion && igual.is_some_and(|v| !opciones().any(|o| *v == **o)) {
                return falla("plantilla_alerta");
            }
        }
        Ok(())
    }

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

    fn revisar(valor: Value) -> (&'static str, u32) {
        match Plantilla::de_fuente(&valor.to_string()) {
            Err(Error::Plantilla(codigo, campo)) => (codigo, campo),
            otro => (otro.err().map_or("", |e| e.codigo()), 0),
        }
    }

    #[test]
    fn las_plantillas_de_monali_son_validas_y_vuelven_a_salir_iguales() {
        let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../../content/templates");
        let archivos: Vec<_> = std::fs::read_dir(dir).unwrap().map(|a| a.unwrap().path()).collect();
        assert!(archivos.len() >= 5);
        for ruta in archivos {
            let fuente = std::fs::read_to_string(&ruta).unwrap();
            let p = Plantilla::de_fuente(&fuente).unwrap();
            assert_eq!(p.clave, ruta.file_stem().unwrap().to_str().unwrap());
            let vuelta = Plantilla::de_fuente(&p.a_fuente().unwrap()).unwrap();
            assert_eq!(serde_json::to_value(&vuelta).unwrap(), serde_json::to_value(&p).unwrap());
            assert_eq!(en_idioma(&p.campos.last().unwrap().etiqueta, "en"), "Suicide risk");
            assert_eq!(en_idioma(&p.campos.last().unwrap().etiqueta, "fr"), "Riesgo suicida");
        }
        assert_eq!(
            (en_idioma(&json!("Sola"), "es"), en_idioma(&json!({ "fr": "Seul" }), "es")),
            ("Sola", "Seul")
        );
    }

    /// Una regla nueva en el esquema que `cumple` no conoce hace fallar esta prueba.
    #[test]
    fn se_revisan_todas_las_reglas_del_esquema() {
        const CONOCIDAS: &str = "$ref type const enum minLength pattern minItems items minProperties required \
             propertyNames properties patternProperties additionalProperties allOf if then";
        fn recorrer(esquema: &Value) {
            for (regla, v) in esquema.as_object().into_iter().flatten() {
                assert!(CONOCIDAS.split_whitespace().any(|c| c == regla), "{regla}");
                match regla.as_str() {
                    "properties" => v.as_object().unwrap().values().for_each(recorrer),
                    "patternProperties" => v.as_object().unwrap().iter().for_each(|(patron, v)| {
                        assert!(sigue(patron, "es"), "{patron}");
                        recorrer(v);
                    }),
                    "allOf" => v.as_array().unwrap().iter().for_each(recorrer),
                    "pattern" => assert!(sigue(v.as_str().unwrap(), "es"), "{v}"),
                    "minLength" | "minItems" | "minProperties" => assert_eq!(v, 1),
                    "additionalProperties" => assert_eq!(v, false),
                    "items" | "propertyNames" | "if" | "then" => recorrer(v),
                    _ => {}
                }
            }
        }
        let mut raiz = REGLAS.clone();
        let raiz = raiz.as_object_mut().unwrap();
        raiz.remove("$defs").unwrap().as_object().unwrap().values().for_each(recorrer);
        ["$schema", "$id", "title"].iter().for_each(|c| drop(raiz.remove(*c).unwrap()));
        recorrer(&Value::Object(raiz.clone()));
    }

    #[test]
    fn dice_que_campo_no_es_valido() {
        let con = |campo: Value| {
            let bueno = json!({ "id": "a", "tipo": "texto_corto", "etiqueta": "A" });
            revisar(json!({ "clave": "t", "nombre": "T", "campos": [bueno, campo] }))
        };
        let campo = |tipo: &str, extra: Value| {
            let mut c = json!({ "id": "x", "tipo": tipo, "etiqueta": "X" });
            c.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
            con(c)
        };
        let dos = json!([{ "valor": "a", "etiqueta": "No" }, { "valor": "b", "etiqueta": "B" }]);
        // Lo que sí vale.
        for (tipo, extra) in [
            ("texto_enriquecido", json!({ "ayuda": { "es": "x", "en-US": "y" }, "obligatorio": true })),
            ("fecha", json!({})),
            ("numero", json!({})),
            ("numero", json!({ "min": 1, "alerta": { "a_lo_mas": 4.5 } })),
            ("escala", json!({ "min": 0, "max": 10, "alerta": { "al_menos": 8, "a_lo_mas": 2 } })),
            ("si_no", json!({ "alerta": { "igual": false } })),
            ("seleccion", json!({ "opciones": dos, "alerta": { "igual": "b" } })),
        ] {
            assert_eq!(campo(tipo, extra.clone()), ("", 0), "{tipo} {extra}");
        }
        let repetida = json!([{ "valor": "a", "etiqueta": "A" }, { "valor": "a", "etiqueta": "B" }]);
        for (tipo, extra, codigo) in [
            ("otro", json!({}), "plantilla_invalida"),
            ("texto_corto", json!({ "id": "Mayúscula" }), "plantilla_invalida"),
            ("texto_corto", json!({ "id": "x".repeat(41) }), "plantilla_invalida"),
            ("texto_corto", json!({ "etiqueta": "" }), "plantilla_texto"),
            ("texto_corto", json!({ "etiqueta": {} }), "plantilla_texto"),
            ("texto_corto", json!({ "etiqueta": { "español": "x" } }), "plantilla_invalida"),
            ("texto_corto", json!({ "etiqueta": 3 }), "plantilla_invalida"),
            ("texto_corto", json!({ "alerta": { "igual": true } }), "plantilla_invalida"),
            ("texto_corto", json!({ "obligatorio": "sí" }), "plantilla_invalida"),
            ("texto_corto", json!({ "sobra": 1 }), "plantilla_invalida"),
            ("escala", json!({ "min": 0 }), "plantilla_invalida"),
            ("escala", json!({ "min": 0, "max": 1.5 }), "plantilla_invalida"),
            ("escala", json!({ "min": 5, "max": 5 }), "plantilla_rango"),
            ("numero", json!({ "min": 5, "max": 4 }), "plantilla_rango"),
            ("numero", json!({ "alerta": {} }), "plantilla_texto"),
            ("numero", json!({ "alerta": { "igual": 1 } }), "plantilla_invalida"),
            ("si_no", json!({ "alerta": { "igual": "a" } }), "plantilla_invalida"),
            ("seleccion", json!({}), "plantilla_invalida"),
            ("seleccion", json!({ "opciones": [] }), "plantilla_vacia"),
            ("seleccion", json!({ "opciones": [{ "valor": "a" }] }), "plantilla_invalida"),
            ("seleccion", json!({ "opciones": repetida }), "plantilla_repetida"),
            ("seleccion", json!({ "opciones": dos, "alerta": { "igual": "c" } }), "plantilla_alerta"),
        ] {
            assert_eq!(campo(tipo, extra.clone()), (codigo, 2), "{tipo} {extra}");
        }
        assert_eq!(con(json!({ "id": "a", "tipo": "fecha", "etiqueta": "B" })), ("plantilla_repetida", 0));
        assert_eq!(revisar(json!({ "clave": "t", "nombre": "", "campos": [] })), ("plantilla_vacia", 0));
        assert_eq!(revisar(json!({ "clave": "t", "nombre": "T" })), ("plantilla_invalida", 0));
        for fuente in ["", "a: [", "clave: t\nclave: t", "- 1", &"#".repeat(MAXIMO + 1)] {
            assert_eq!(Plantilla::de_fuente(fuente).err().unwrap().codigo(), "plantilla_invalida");
        }
    }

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
