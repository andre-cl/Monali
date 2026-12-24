//! Los sobres de un expediente, con los mismos contextos que `backend/apps/records/client.py` y
//! `frontend/src/records/client.ts` (`spec/record-client-vectors.json`). El contexto ata cada sobre
//! a su lugar: movido a otra nota o a otra revisión, no abre.

use std::collections::BTreeMap;

use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};
use zeroize::Zeroizing;

use crate::llaves::{self, Uid, hex, subllave};
use crate::sodio::{self, Llave};
use crate::{Error, Resultado, sobre};

const REMOTA: &str = ":remota:";

/// Un lugar del expediente donde va un sobre.
#[derive(Clone, Copy)]
pub enum Parte<'a> {
    Seccion {
        nombre: &'a str,
        version: u32,
    },
    Nota {
        uid: &'a Uid,
        rev: u32,
    },
    Anexo {
        nota: &'a Uid,
        uid: &'a Uid,
    },
    Tarea {
        uid: &'a Uid,
        rev: u32,
    },
    AdjuntoContenido {
        uid: &'a Uid,
        de: Padre<'a>,
    },
    AdjuntoMeta {
        uid: &'a Uid,
        de: Padre<'a>,
    },
    Resultado {
        uid: &'a Uid,
    },
    Consentimiento {
        uid: &'a Uid,
    },
    /// Una sección o un anexo que todavía se está escribiendo. Solo existe en Lite.
    Borrador {
        lugar: &'a str,
    },
}

/// De qué cuelga un adjunto.
#[derive(Clone, Copy)]
pub enum Padre<'a> {
    Expediente,
    Nota(&'a Uid),
    Anexo { nota: &'a Uid, uid: &'a Uid },
}

impl Padre<'_> {
    fn prefijo(self) -> String {
        match self {
            Self::Expediente => String::new(),
            Self::Nota(nota) => format!("nota:{nota}:"),
            Self::Anexo { nota, uid } => format!("nota:{nota}:anexo:{uid}:"),
        }
    }
}

impl Parte<'_> {
    fn contexto(self, expediente: &Uid) -> String {
        let lugar = match self {
            Self::Seccion { nombre, version } => format!("{nombre}:{version}"),
            Self::Nota { uid, rev } => format!("nota:{uid}:{rev}"),
            Self::Anexo { nota, uid } => format!("nota:{nota}:anexo:{uid}"),
            Self::Tarea { uid, rev } => format!("tarea:{uid}:{rev}"),
            Self::AdjuntoContenido { uid, de } => format!("{}adjunto:{uid}:contenido", de.prefijo()),
            Self::AdjuntoMeta { uid, de } => format!("{}adjunto:{uid}:meta", de.prefijo()),
            Self::Resultado { uid } => format!("prueba:{uid}"),
            Self::Consentimiento { uid } => format!("consentimiento:{uid}"),
            Self::Borrador { lugar } => format!("borrador:{lugar}"),
        };
        format!("record:{expediente}:{lugar}")
    }
}

/// Una versión de la llave de un expediente. Sin `Debug`: lleva la llave.
pub struct LlaveExpediente {
    expediente: Uid,
    version: u32,
    llave: Zeroizing<Llave>,
}

impl LlaveExpediente {
    /// La primera versión, para un expediente nuevo.
    pub fn nueva(expediente: Uid) -> Self {
        Self::de(expediente, 1, llaves::nueva())
    }

    pub fn de(expediente: Uid, version: u32, llave: Zeroizing<Llave>) -> Self {
        Self { expediente, version, llave }
    }

    /// Solo para envolverla en un sobre o en un paquete.
    pub fn llave(&self) -> &Llave {
        &self.llave
    }

    pub fn key_id(&self) -> String {
        format!("rec:{}:{}", self.expediente.hex(), self.version)
    }

    pub fn cifrar(&self, parte: Parte<'_>, claro: &[u8]) -> Vec<u8> {
        sobre::cifrar(&self.llave, &self.key_id(), claro, &parte.contexto(&self.expediente))
    }

    pub fn abrir(&self, parte: Parte<'_>, datos: &[u8]) -> Resultado<Zeroizing<Vec<u8>>> {
        sobre::abrir(&self.llave, datos, &parte.contexto(&self.expediente)).map(Zeroizing::new)
    }

    pub fn cifrar_json(&self, parte: Parte<'_>, datos: &impl Serialize) -> Resultado<Vec<u8>> {
        let claro = Zeroizing::new(serde_json::to_vec(datos).map_err(|_| Error::Cripto("formato"))?);
        Ok(self.cifrar(parte, &claro))
    }

    pub fn abrir_json<T: DeserializeOwned>(&self, parte: Parte<'_>, datos: &[u8]) -> Resultado<T> {
        serde_json::from_slice(&self.abrir(parte, datos)?).map_err(|_| Error::Cripto("formato"))
    }

    /// Un resultado o un consentimiento que el paciente contestó en un link. No tenía la llave del
    /// expediente: selló a la pública del link, cuya privada se deriva de esa llave. El contexto va
    /// dentro, porque un sello no admite datos asociados.
    pub fn abrir_remoto(&self, parte: Parte<'_>, datos: &[u8]) -> Resultado<Map<String, Value>> {
        let formato = || Error::Cripto("formato");
        let key_id = sobre::key_id(datos)?;
        let link = key_id.rsplit_once(REMOTA).ok_or_else(formato)?.1;
        if link.len() != 32 || !link.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')) {
            return Err(formato());
        }
        let privada = subllave(&self.llave, &format!("monali:prueba-remota:v1:{link}"));
        let claro = Zeroizing::new(sobre::abrir_sello(&sodio::publica(&privada), &privada, datos)?);
        let mut json: Map<String, Value> = serde_json::from_slice(&claro).map_err(|_| formato())?;
        // Si no cuadra, lo movieron a otro resultado o consentimiento.
        match json.remove("contexto") {
            Some(Value::String(c)) if c == parte.contexto(&self.expediente) => Ok(json),
            _ => Err(Error::Cripto("autenticacion")),
        }
    }
}

/// El key_id de la llave de expediente que abre este sobre, también si llegó por un link.
pub fn key_id_de(datos: &[u8]) -> Resultado<String> {
    let id = sobre::key_id(datos)?;
    Ok(id.split_once(REMOTA).map_or(id.as_str(), |(llave, _)| llave).to_owned())
}

/// El texto que ve el paciente: cada `{{variable}}` de la plantilla con su valor, o vacía.
pub fn llenar_consentimiento(plantilla: &str, valores: &BTreeMap<String, String>) -> String {
    fn variable(s: &str) -> Option<(&str, &str)> {
        let (nombre, sigue) = s.strip_prefix("{{")?.split_once("}}")?;
        let nombre = nombre.trim();
        let valido = !nombre.is_empty() && nombre.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_');
        valido.then_some((nombre, sigue))
    }
    let (mut out, mut resto) = (String::new(), plantilla);
    while let Some(i) = resto.find("{{") {
        out.push_str(&resto[..i]);
        resto = &resto[i..];
        if let Some((nombre, sigue)) = variable(resto) {
            out.push_str(valores.get(nombre).map_or("", String::as_str));
            resto = sigue;
        } else {
            out.push('{');
            resto = &resto[1..];
        }
    }
    out + resto
}

/// La huella del texto que se firmó; se guarda en claro para comprobarlo al abrirlo.
pub fn sha256_del_texto(texto: &str) -> String {
    hex(&sodio::sha256(texto.as_bytes()))
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::pruebas::{b64, expediente as vectores, fija, texto};

    fn uid(v: &Value) -> Uid {
        Uid::leer(texto(v)).unwrap()
    }

    fn n(v: &Value) -> u32 {
        v.as_u64().unwrap() as u32
    }

    fn llave(v: &Value) -> LlaveExpediente {
        let llave = LlaveExpediente::de(uid(&v["record_uid"]), 1, Zeroizing::new(fija(&v["key"])));
        assert_eq!(llave.key_id(), texto(&v["key_id"]));
        assert_eq!(*llave.llave(), fija(&v["key"]));
        llave
    }

    /// Abre el del vector y uno propio; en otro lugar, ninguno de los dos.
    fn ida_y_vuelta(llave: &LlaveExpediente, parte: Parte<'_>, sobre: &Value, claro: &[u8]) {
        let otro = Uid::nuevo();
        for datos in [b64(sobre), llave.cifrar(parte, claro)] {
            assert_eq!(*llave.abrir(parte, &datos).unwrap(), claro);
            assert_eq!(key_id_de(&datos).unwrap(), llave.key_id());
            let error = llave.abrir(Parte::Tarea { uid: &otro, rev: 1 }, &datos).unwrap_err();
            assert_eq!(error.codigo(), "autenticacion");
        }
    }

    fn ida_y_vuelta_json(llave: &LlaveExpediente, parte: Parte<'_>, sobre: &Value, datos: &Value) {
        assert_eq!(llave.abrir_json::<Value>(parte, &b64(sobre)).unwrap(), *datos);
        let mio = llave.cifrar_json(parte, datos).unwrap();
        ida_y_vuelta(llave, parte, sobre, &llave.abrir(parte, &b64(sobre)).unwrap());
        assert_eq!(llave.abrir_json::<Value>(parte, &mio).unwrap(), *datos);
    }

    #[test]
    fn secciones_notas_anexos_y_tareas() {
        let v = vectores();
        let k = llave(&v);
        let (s, nota, anexo, tarea) = (&v["section"], &v["note"], &v["addendum"], &v["task"]);
        let seccion = Parte::Seccion { nombre: texto(&s["section"]), version: n(&s["version"]) };
        ida_y_vuelta_json(&k, seccion, &s["sobre"], &s["data"]);
        let uid_nota = uid(&nota["note_uid"]);
        let parte = Parte::Nota { uid: &uid_nota, rev: n(&nota["rev"]) };
        ida_y_vuelta_json(&k, parte, &nota["sobre"], &nota["data"]);
        let parte = Parte::Anexo { nota: &uid(&anexo["note_uid"]), uid: &uid(&anexo["uid"]) };
        ida_y_vuelta(&k, parte, &anexo["sobre"], texto(&anexo["text"]).as_bytes());
        let parte = Parte::Tarea { uid: &uid(&tarea["uid"]), rev: n(&tarea["rev"]) };
        ida_y_vuelta(&k, parte, &tarea["sobre"], texto(&tarea["text"]).as_bytes());
    }

    #[test]
    fn adjuntos_del_expediente_de_una_nota_y_de_un_anexo() {
        let v = vectores();
        let (k, a) = (llave(&v), &v["attachment"]);
        let (suelto, claro) = (uid(&a["uid"]), b64(&a["content_plain"]));
        let meta = Parte::AdjuntoMeta { uid: &suelto, de: Padre::Expediente };
        ida_y_vuelta_json(&k, meta, &a["meta"], &a["meta_data"]);
        let parte = Parte::AdjuntoContenido { uid: &suelto, de: Padre::Expediente };
        ida_y_vuelta(&k, parte, &a["content"], &claro);
        for a in [&v["note_attachment"], &v["addendum_attachment"]] {
            let (mio, nota) = (uid(&a["uid"]), uid(&a["note_uid"]));
            let anexo = a["addendum_uid"].is_string().then(|| uid(&a["addendum_uid"]));
            let de = anexo.as_ref().map_or(Padre::Nota(&nota), |uid| Padre::Anexo { nota: &nota, uid });
            assert_eq!(de.prefijo(), format!("{}:", texto(&a["parent"])));
            ida_y_vuelta(&k, Parte::AdjuntoContenido { uid: &mio, de }, &a["content"], &claro);
        }
    }

    #[test]
    fn resultados_y_consentimientos() {
        let v = vectores();
        let (k, r, c) = (llave(&v), &v["result"], &v["consent"]);
        ida_y_vuelta_json(&k, Parte::Resultado { uid: &uid(&r["uid"]) }, &r["sobre"], &r["data"]);
        ida_y_vuelta_json(&k, Parte::Consentimiento { uid: &uid(&c["uid"]) }, &c["sobre"], &c["data"]);
        let valores = serde_json::from_value(c["values"].clone()).unwrap();
        let llenado = llenar_consentimiento(texto(&c["template"]), &valores);
        assert_eq!(llenado, texto(&c["text"]));
        assert_eq!(sha256_del_texto(&llenado), texto(&c["sha256"]));
        assert_eq!(texto(&c["sha256"]), texto(&v["remote_consent"]["texto_sha256"]));
    }

    #[test]
    fn llena_solo_lo_que_es_una_variable() {
        let valores = BTreeMap::from([("a".to_owned(), "{{b}}".to_owned()), ("b".into(), "ñ".into())]);
        for (plantilla, esperado) in [
            ("{{a}}{{ b }}", "{{b}}ñ"),
            ("{{{b}}}", "{ñ}"),
            ("{{}} {{b", "{{}} {{b"),
            ("é {{b c}} {{b}}", "é {{b c}} ñ"),
        ] {
            assert_eq!(llenar_consentimiento(plantilla, &valores), esperado);
        }
    }

    #[test]
    fn lee_lo_que_llego_por_un_link() {
        let v = vectores();
        let (k, r, c) = (llave(&v), &v["remote_result"], &v["remote_consent"]);
        let (uid_r, uid_c) = (uid(&r["uid"]), uid(&c["uid"]));
        let link = uid(&r["link_uid"]).hex();
        let par = subllave(k.llave(), &format!("monali:prueba-remota:v1:{link}"));
        assert_eq!(sodio::publica(&par).as_slice(), b64(&r["public"]));
        for (caso, parte, otra) in [
            (r, Parte::Resultado { uid: &uid_r }, Parte::Resultado { uid: &uid_c }),
            (c, Parte::Consentimiento { uid: &uid_c }, Parte::Resultado { uid: &uid_c }),
        ] {
            let datos = b64(&caso["sobre"]);
            assert_eq!(sobre::key_id(&datos).unwrap(), texto(&caso["key_id"]));
            assert_eq!(key_id_de(&datos).unwrap(), k.key_id());
            assert_eq!(Value::Object(k.abrir_remoto(parte, &datos).unwrap()), caso["data"]);
            assert_eq!(k.abrir_remoto(otra, &datos).unwrap_err().codigo(), "autenticacion");
            let ajena = LlaveExpediente::nueva(Uid::nuevo());
            assert_eq!(ajena.abrir_remoto(parte, &datos).unwrap_err().codigo(), "autenticacion");
        }
    }

    #[test]
    fn un_remoto_mal_formado_se_rechaza() {
        let v = vectores();
        let (k, uid) = (llave(&v), uid(&v["remote_result"]["uid"]));
        let parte = Parte::Resultado { uid: &uid };
        let link = "0".repeat(32);
        let publica = sodio::publica(&subllave(k.llave(), &format!("monali:prueba-remota:v1:{link}")));
        let id = |link: &str| format!("{}{REMOTA}{link}", k.key_id());
        for (id, claro, codigo) in [
            (k.key_id(), "{}", "formato"),
            (id("corto"), "{}", "formato"),
            (id(&"Z".repeat(32)), "{}", "formato"),
            (id(&link), "no es json", "formato"),
            (id(&link), "{}", "autenticacion"),
        ] {
            let datos = sobre::sellar(&publica, &id, claro.as_bytes());
            assert_eq!(k.abrir_remoto(parte, &datos).unwrap_err().codigo(), codigo, "{claro}");
        }
        assert_eq!(k.abrir_remoto(parte, b"").unwrap_err().codigo(), "formato");
    }

    #[test]
    fn un_json_que_no_se_puede_leer_o_escribir_es_un_error() {
        let k = LlaveExpediente::nueva(Uid::nuevo());
        let parte = Parte::Seccion { nombre: "historia", version: 1 };
        let datos = k.cifrar(parte, b"{");
        assert_eq!(k.abrir_json::<Value>(parte, &datos).unwrap_err().codigo(), "formato");
        let sin_texto = BTreeMap::from([(vec![1], json!(null))]); // JSON solo admite texto como clave
        assert_eq!(k.cifrar_json(parte, &sin_texto).unwrap_err().codigo(), "formato");
    }
}
