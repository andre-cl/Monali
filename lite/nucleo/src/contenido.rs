//! Lo que lleva dentro un paquete `.monali`, con los campos que espera la importación de Monali
//! (`backend/apps/transfers/imports.py`) y los que agrega `frontend/src/export/exportar.ts`.
//!
//! Nada se pierde en silencio: un campo que Lite no conoce queda en el `extra` de su objeto y una
//! entrada que no conoce queda en `otras`; las dos se vuelven a escribir. Lo que no se puede leer
//! es un error que dice en qué parte está.
//!
//! Ningún tipo tiene `Debug`: traen nombres, teléfonos y llaves.

use std::collections::BTreeMap;

use base64::prelude::*;
use serde::de::{DeserializeOwned, Error as _, Unexpected, Visitor};
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{Map, Value};
use zeroize::Zeroizing;

use crate::expediente::{LlaveExpediente, Padre, key_id_de};
use crate::llaves::{Costo, Uid};
use crate::plantilla::Plantilla;
use crate::sodio::{LLAVE, Llave};
use crate::{Error, Resultado, paquete};

const CAPA_A: &str = "capa-a.json";

type Extra = Map<String, Value>;

/// Bytes que en el JSON van en base64 (URL, sin relleno). Se guardan tal cual: de ellos dependen
/// las firmas.
#[derive(Clone, PartialEq, Eq)]
pub struct Bytes(pub Vec<u8>);

/// La llave de un expediente, abierta. Se borra de la memoria al soltarla.
pub struct LlaveAbierta(pub Zeroizing<Llave>);

impl Serialize for Bytes {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&BASE64_URL_SAFE_NO_PAD.encode(&self.0))
    }
}

impl<'de> Deserialize<'de> for Bytes {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        let texto = String::deserialize(d)?;
        BASE64_URL_SAFE_NO_PAD.decode(texto).map(Self).map_err(|_| D::Error::custom("base64"))
    }
}

impl Serialize for LlaveAbierta {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&Zeroizing::new(BASE64_URL_SAFE_NO_PAD.encode(*self.0)))
    }
}

impl<'de> Deserialize<'de> for LlaveAbierta {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        // Con un visitante, el texto se lee en su lugar: no queda una copia de la llave en memoria.
        struct Lee;
        impl Visitor<'_> for Lee {
            type Value = LlaveAbierta;

            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("una llave de 32 bytes en base64")
            }

            fn visit_str<E: serde::de::Error>(self, texto: &str) -> Result<LlaveAbierta, E> {
                let mut llave = Zeroizing::new([0; LLAVE]);
                match BASE64_URL_SAFE_NO_PAD.decode_slice(texto, &mut *llave) {
                    Ok(LLAVE) => Ok(LlaveAbierta(llave)),
                    _ => Err(E::invalid_value(Unexpected::Other("otra cosa"), &self)),
                }
            }
        }
        d.deserialize_str(Lee)
    }
}

/// Lo administrativo. Fechas, horas y montos van como texto, igual que en el archivo.
#[derive(Serialize, Deserialize)]
pub struct CapaA {
    pub pacientes: Vec<Paciente>,
    pub tipos: Vec<TipoDeCita>,
    pub citas: Vec<Cita>,
    pub pagos: Vec<Pago>,
    pub gastos: Vec<Gasto>,
    pub salas: Vec<Sala>,
    pub personas: Vec<Persona>,
    pub plantillas: Vec<VersionDePlantilla>,
    /// Quién exportó: un `id` de `personas`.
    pub yo: i64,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Paciente {
    pub id: i64,
    pub nombres: String,
    pub apellidos: String,
    pub alta: String,
    pub ultima_atencion: Option<String>,
    pub archivado: Option<String>,
    #[serde(default)]
    pub ejemplo: bool,
    /// También los demás datos del paciente: contacto, domicilio y lo propio de su país.
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct TipoDeCita {
    pub id: i64,
    pub nombre: String,
    pub duracion: u32,
    pub precio: String,
    pub color: String,
    pub modalidad: String,
    pub activo: bool,
    pub prueba: Option<i64>,
    #[serde(default)]
    pub reservable: bool,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Cita {
    pub uid: Uid,
    pub terapeuta: i64,
    pub paciente: i64,
    pub tipo: i64,
    /// Sin sala es en línea.
    pub sala: Option<i64>,
    pub inicio: String,
    pub fin: String,
    pub estado: String,
    pub confirmo_asistencia: Option<String>,
    pub precio: Option<String>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Pago {
    pub uid: Uid,
    pub numero: u64,
    pub monto: String,
    pub tipo: String,
    pub metodo: String,
    pub pagado: String,
    pub cita: Uid,
    pub anulado_el: Option<String>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Gasto {
    pub uid: Uid,
    pub concepto: String,
    pub categoria: String,
    pub monto: String,
    pub fecha: String,
    pub terapeuta: Option<i64>,
    pub sala: Option<i64>,
    #[serde(default)]
    pub mensual: bool,
    pub hasta: Option<String>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Sala {
    pub id: i64,
    pub nombre: String,
    pub consultorio: String,
    #[serde(default)]
    pub direccion: String,
    #[serde(flatten)]
    pub extra: Extra,
}

/// Quien puede aparecer como autor, con la pública que verifica lo que firmó.
#[derive(Serialize, Deserialize)]
pub struct Persona {
    pub id: i64,
    pub nombre: String,
    #[serde(default)]
    pub cedula: String,
    pub firma_publica: Option<Bytes>,
    #[serde(flatten)]
    pub extra: Extra,
}

/// Las propias llevan su fuente en YAML; las incluidas se emparejan por clave y versión.
#[derive(Serialize, Deserialize)]
pub struct VersionDePlantilla {
    pub id: i64,
    pub plantilla: i64,
    pub clave: String,
    pub tipo: String,
    pub version: u32,
    pub propia: bool,
    #[serde(default)]
    pub fuente: String,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Expediente {
    pub uid: Uid,
    pub pacientes: Vec<i64>,
    pub creado: String,
    /// key_id -> llave. Vacío si quien exportó no podía abrir el expediente.
    #[serde(default)]
    pub llaves_abiertas: BTreeMap<String, LlaveAbierta>,
    /// La última versión de cada sección; todas van en `historial`.
    pub secciones: BTreeMap<String, Seccion>,
    pub historial: Vec<Seccion>,
    pub notas: Vec<Nota>,
    pub adjuntos: Vec<Adjunto>,
    pub pruebas: Vec<Prueba>,
    pub consentimientos: Vec<Consentimiento>,
    pub tareas: Vec<Tarea>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Seccion {
    /// Solo en `historial`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seccion: Option<String>,
    pub version: u32,
    pub sobre: Bytes,
    pub autor: i64,
    pub fecha: String,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Nota {
    pub uid: Uid,
    pub autor: i64,
    pub plantilla: i64,
    pub version_plantilla: u32,
    pub rev: u32,
    pub sobre: Bytes,
    pub con_alerta: bool,
    pub firmada: bool,
    pub fecha_firma: Option<String>,
    pub sha256: Option<String>,
    pub firma_autor: Option<Bytes>,
    pub autor_firma_publica: Option<Bytes>,
    pub creada: String,
    pub actualizada: String,
    #[serde(default)]
    pub anexos: Vec<Anexo>,
    #[serde(default)]
    pub adjuntos: Vec<Adjunto>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Anexo {
    pub uid: Uid,
    pub autor: i64,
    pub sobre: Bytes,
    pub fecha: String,
    #[serde(default)]
    pub adjuntos: Vec<Adjunto>,
    #[serde(flatten)]
    pub extra: Extra,
}

/// El sobre del contenido va aparte, en `Contenido::adjuntos`.
#[derive(Clone, Serialize, Deserialize)]
pub struct Adjunto {
    pub uid: Uid,
    pub meta: Bytes,
    pub tamano: u64,
    pub fecha: String,
    pub nota: Option<Uid>,
    pub anexo: Option<Uid>,
    pub archivado: Option<String>,
    pub autor: i64,
    pub firma: Option<Bytes>,
    pub autor_firma_publica: Option<Bytes>,
    #[serde(flatten)]
    pub extra: Extra,
}

impl Adjunto {
    pub fn padre(&self) -> Padre<'_> {
        match (&self.nota, &self.anexo) {
            (Some(nota), Some(uid)) => Padre::Anexo { nota, uid },
            (Some(nota), None) => Padre::Nota(nota),
            (None, _) => Padre::Expediente,
        }
    }
}

#[derive(Serialize, Deserialize)]
pub struct Prueba {
    pub uid: Uid,
    pub prueba: i64,
    pub version_prueba: u32,
    /// De un link o de una sesión: lo dice el key_id del sobre.
    pub sobre: Bytes,
    pub con_alerta: bool,
    pub origen: String,
    pub autor: i64,
    pub fecha: String,
    pub adjunto: Option<Uid>,
    pub cita: Option<Uid>,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Consentimiento {
    pub uid: Uid,
    pub tipo: String,
    pub metodo: String,
    /// El `id` de una versión de plantilla de la capa A.
    pub plantilla_version: Option<i64>,
    #[serde(default)]
    pub texto_sha256: String,
    pub sobre: Bytes,
    pub adjunto: Option<Uid>,
    pub autor: i64,
    pub firmado: String,
    pub revocado: Option<String>,
    pub ip: Option<String>,
    #[serde(default)]
    pub user_agent: String,
    #[serde(flatten)]
    pub extra: Extra,
}

#[derive(Serialize, Deserialize)]
pub struct Tarea {
    pub uid: Uid,
    pub autor: i64,
    pub paciente: Option<i64>,
    pub rev: u32,
    pub sobre: Bytes,
    pub fecha_limite: Option<String>,
    pub estado: String,
    #[serde(default)]
    pub enviar_al_paciente: bool,
    pub actualizada: String,
    #[serde(flatten)]
    pub extra: Extra,
}

impl Expediente {
    /// La llave que abre un sobre de este expediente; `None` si el paquete no la trae.
    pub fn llave_de(&self, sobre: &[u8]) -> Resultado<Option<LlaveExpediente>> {
        let key_id = key_id_de(sobre)?;
        Ok(self.llaves_abiertas.get(&key_id).and_then(|llave| {
            let version = self.version_de(&key_id)?;
            Some(LlaveExpediente::de(self.uid.clone(), version, llave.0.clone()))
        }))
    }

    /// La versión de una llave de este expediente; `None` si el key_id es de otro o no es válido.
    fn version_de(&self, key_id: &str) -> Option<u32> {
        let version = key_id.strip_prefix(&format!("rec:{}:", self.uid.hex()))?;
        version.parse().ok().filter(|v: &u32| *v > 0 && v.to_string() == version)
    }
}

/// Un paquete completo, ya leído.
pub struct Contenido {
    /// Lo del manifiesto que no son hashes: versión de la app, organización y quién exportó.
    pub manifiesto: Extra,
    pub capa_a: CapaA,
    pub expedientes: Vec<Expediente>,
    /// El sobre del contenido de cada adjunto, tal cual.
    pub adjuntos: BTreeMap<Uid, Vec<u8>>,
    /// "id-versión" -> la plantilla con la que se escribieron las notas.
    pub plantillas: BTreeMap<String, Plantilla>,
    /// Entradas que Lite no conoce, por nombre.
    pub otras: BTreeMap<String, Zeroizing<Vec<u8>>>,
}

fn leer_json<T: DeserializeOwned>(datos: &[u8], parte: &'static str) -> Resultado<T> {
    // El detalle de serde puede citar lo que leyó (un nombre, una llave): no sale de aquí.
    serde_json::from_slice(datos).map_err(|_| Error::Contenido(parte))
}

impl Contenido {
    /// Lee el paquete completo o falla: `Error::Paquete` si el archivo no abre o le falta algo,
    /// `Error::Contenido` si abre y Lite no lo entiende.
    pub fn leer(datos: &[u8], frase: &str) -> Resultado<Self> {
        let mut paquete = paquete::abrir(datos, frase)?;
        let alterado = || Error::Paquete("alterado");
        let capa_a = leer_json(&paquete.entradas.remove(CAPA_A).ok_or_else(alterado)?, "capa-a")?;
        let mut leido = Self {
            manifiesto: paquete.extra,
            capa_a,
            expedientes: Vec::new(),
            adjuntos: BTreeMap::new(),
            plantillas: BTreeMap::new(),
            otras: BTreeMap::new(),
        };
        for (nombre, mut datos) in paquete.entradas {
            let en = |carpeta: &str, fin: &str| Some(nombre.strip_prefix(carpeta)?.strip_suffix(fin));
            if let Some(uid) = en("expedientes/", ".json") {
                let e: Expediente = leer_json(&datos, "expedientes")?;
                let llaves_propias = e.llaves_abiertas.keys().all(|id| e.version_de(id).is_some());
                if uid.and_then(Uid::leer).as_ref() != Some(&e.uid) || !llaves_propias {
                    return Err(Error::Contenido("expedientes"));
                }
                leido.expedientes.push(e);
            } else if let Some(uid) = en("adjuntos/", "") {
                let uid = uid.and_then(Uid::leer).ok_or(Error::Contenido("adjuntos"))?;
                leido.adjuntos.insert(uid, std::mem::take(&mut *datos));
            } else if let Some(id) = en("plantillas/", ".json") {
                let id = id.ok_or(Error::Contenido("plantillas"))?;
                leido.plantillas.insert(id.to_owned(), leer_json(&datos, "plantillas")?);
            } else {
                leido.otras.insert(nombre, datos);
            }
        }
        // Un adjunto anunciado sin su contenido no se puede dejar pasar callado.
        let mut anunciados = leido.expedientes.iter().flat_map(|e| &e.adjuntos);
        if anunciados.any(|a| !leido.adjuntos.contains_key(&a.uid)) {
            return Err(alterado());
        }
        Ok(leido)
    }

    pub fn escribir(&self, frase: &str, costo: Costo) -> Resultado<Vec<u8>> {
        let mut json = vec![(CAPA_A.to_owned(), paquete::json(&self.capa_a)?)];
        for e in &self.expedientes {
            json.push((format!("expedientes/{}.json", e.uid), paquete::json(e)?));
        }
        for (id, plantilla) in &self.plantillas {
            json.push((format!("plantillas/{id}.json"), paquete::json(plantilla)?));
        }
        let adjuntos: Vec<_> = self.adjuntos.iter().map(|(uid, d)| (format!("adjuntos/{uid}"), d)).collect();
        let mut entradas: Vec<(&str, &[u8])> = json.iter().map(|(n, d)| (n.as_str(), &d[..])).collect();
        entradas.extend(adjuntos.iter().map(|(n, d)| (n.as_str(), &d[..])));
        entradas.extend(self.otras.iter().map(|(n, d)| (n.as_str(), &d[..])));
        let mut extra = self.manifiesto.clone();
        extra.insert("conteos".into(), self.conteos());
        paquete::cifrar(&entradas, extra, frase, costo)
    }

    /// Los mismos que calcula Monali al exportar; uno que Lite no conozca se conserva.
    fn conteos(&self) -> Value {
        let suma = |de: fn(&Expediente) -> usize| self.expedientes.iter().map(de).sum::<usize>();
        let mut conteos =
            self.manifiesto.get("conteos").and_then(Value::as_object).cloned().unwrap_or_default();
        for (nombre, cuantos) in [
            ("pacientes", self.capa_a.pacientes.len()),
            ("citas", self.capa_a.citas.len()),
            ("pagos", self.capa_a.pagos.len()),
            ("gastos", self.capa_a.gastos.len()),
            ("expedientes", self.expedientes.len()),
            ("notas", suma(|e| e.notas.len())),
            ("anexos", suma(|e| e.notas.iter().map(|n| n.anexos.len()).sum())),
            ("adjuntos", self.adjuntos.len()),
            ("pruebas", suma(|e| e.pruebas.len())),
            ("consentimientos", suma(|e| e.consentimientos.len())),
            ("tareas", suma(|e| e.tareas.len())),
        ] {
            conteos.insert(nombre.into(), cuantos.into());
        }
        conteos.into()
    }
}
