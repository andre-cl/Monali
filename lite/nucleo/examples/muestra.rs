//! Escribe `tests/muestras/de-lite.monali`, el paquete sintético que abre Monali en
//! `frontend/src/export/lite.test.ts`. Se corre con `make lite-muestras`.

use std::collections::BTreeMap;
use std::error::Error;

use monali_nucleo::contenido::{
    Adjunto, Anexo, Bytes, Consentimiento, Contenido, Expediente, LlaveAbierta, Nota, Prueba, Seccion, Tarea,
};
use monali_nucleo::expediente::{LlaveExpediente, Padre, Parte, llenar_consentimiento, sha256_del_texto};
use monali_nucleo::identidad::{AdjuntoFirmado, Firma, Identidad, NotaFirmada};
use monali_nucleo::llaves::{Costo, Uid};
use monali_nucleo::plantilla::Plantilla;
use serde_json::{Map, Value, json};

const FRASE: &str = "muestra sintética sin datos reales";
const FECHA: &str = "2026-11-20T18:00:00Z";
const PDF: &[u8] = "%PDF-1.4 sintético".as_bytes();

type Nada = Map<String, Value>;

fn main() -> Result<(), Box<dyn Error>> {
    let yo = Identidad::nueva();
    let publica = || Some(Bytes(yo.publica_firma.to_vec()));
    let uid = Uid::nuevo();
    let llave = LlaveExpediente::nueva(uid.clone());
    let (uid_nota, uid_borrador, uid_anexo) = (Uid::nuevo(), Uid::nuevo(), Uid::nuevo());
    let (uid_prueba, uid_consentimiento, uid_tarea) = (Uid::nuevo(), Uid::nuevo(), Uid::nuevo());

    let mut adjuntos = BTreeMap::new();
    let mut adjunto =
        |claro: &[u8], nota: Option<&Uid>, anexo: Option<&Uid>| -> Result<Adjunto, Box<dyn Error>> {
            let nuevo = Uid::nuevo();
            let de = match (nota, anexo) {
                (Some(nota), Some(uid)) => Padre::Anexo { nota, uid },
                (Some(nota), None) => Padre::Nota(nota),
                _ => Padre::Expediente,
            };
            let meta = json!({ "nombre": "estudio sintético.pdf", "tipo": "application/pdf" });
            let meta = llave.cifrar_json(Parte::AdjuntoMeta { uid: &nuevo, de }, &meta)?;
            let contenido = llave.cifrar(Parte::AdjuntoContenido { uid: &nuevo, de }, claro);
            let firma = yo.firmar_adjunto(&AdjuntoFirmado {
                expediente: &uid,
                nota,
                anexo,
                adjunto: &nuevo,
                meta: &meta,
                contenido: &contenido,
            });
            let tamano = contenido.len() as u64;
            adjuntos.insert(nuevo.clone(), contenido);
            Ok(Adjunto {
                uid: nuevo,
                meta: Bytes(meta),
                tamano,
                fecha: FECHA.into(),
                nota: nota.cloned(),
                anexo: anexo.cloned(),
                archivado: None,
                autor: 1,
                firma: Some(Bytes(firma.to_vec())),
                autor_firma_publica: publica(),
                extra: Nada::new(),
            })
        };
    let mut grande = vec![0; 70_000]; // más de un trozo de 64 KiB
    grande[..PDF.len()].copy_from_slice(PDF);
    let suelto = adjunto(&grande, None, None)?;
    let de_nota = adjunto(PDF, Some(&uid_nota), None)?;
    let de_anexo = adjunto(PDF, Some(&uid_nota), Some(&uid_anexo))?;

    let plantilla: Plantilla = serde_json::from_value(json!({
        "clave": "sesion",
        "nombre": { "es": "Sesión", "en": "Session" },
        "campos": [
            { "id": "motivo", "tipo": "texto_enriquecido", "etiqueta": "Motivo", "obligatorio": true },
            { "id": "horas", "tipo": "numero", "etiqueta": "Horas", "alerta": { "a_lo_mas": 4.5 } },
        ],
    }))?;
    let nota = |uid: &Uid, campos: Value| -> Result<Nota, Box<dyn Error>> {
        let valores = campos.as_object().ok_or("campos")?;
        let alertas = plantilla.revisar(valores, true)?;
        let datos = json!({ "campos": campos, "alertas": alertas });
        Ok(Nota {
            uid: uid.clone(),
            autor: 1,
            plantilla: 7,
            version_plantilla: 1,
            rev: 1,
            sobre: Bytes(llave.cifrar_json(Parte::Nota { uid, rev: 1 }, &datos)?),
            con_alerta: !alertas.is_empty(),
            firmada: false,
            fecha_firma: None,
            sha256: None,
            firma_autor: None,
            autor_firma_publica: publica(),
            creada: FECHA.into(),
            actualizada: FECHA.into(),
            anexos: Vec::new(),
            adjuntos: Vec::new(),
            extra: Nada::new(),
        })
    };
    let mut firmada = nota(&uid_nota, json!({ "motivo": "Durmió **mejor**", "horas": 4.5 }))?;
    let firma_adjunto = Firma::try_from(&*de_nota.firma.as_ref().ok_or("firma")?.0)?;
    let firma = yo.firmar_nota(&NotaFirmada {
        expediente: &uid,
        nota: &uid_nota,
        rev: firmada.rev,
        sobre: &firmada.sobre.0,
        adjuntos: &[(&de_nota.uid, Some(&firma_adjunto))],
    });
    firmada.firmada = true;
    firmada.fecha_firma = Some(FECHA.into());
    firmada.firma_autor = Some(Bytes(firma.to_vec()));
    firmada.adjuntos = vec![de_nota.clone()];
    let parte = Parte::Anexo { nota: &uid_nota, uid: &uid_anexo };
    firmada.anexos = vec![Anexo {
        uid: uid_anexo.clone(),
        autor: 1,
        sobre: Bytes(llave.cifrar(parte, "Aclaración sintética".as_bytes())),
        fecha: FECHA.into(),
        adjuntos: vec![de_anexo.clone()],
        extra: Nada::new(),
    }];

    let parte = Parte::Seccion { nombre: "historia", version: 1 };
    let sobre = Bytes(llave.cifrar_json(parte, &json!({ "motivo": "Versión 1" }))?);
    let seccion = |seccion: Option<&str>| Seccion {
        seccion: seccion.map(str::to_owned),
        version: 1,
        sobre: sobre.clone(),
        autor: 1,
        fecha: FECHA.into(),
        extra: Nada::new(),
    };
    let resultado = json!({
        "respuestas": { "r1": 2, "r2": 1 },
        "puntajes": { "total": { "puntaje": 3, "corte": 0 } },
        "alertas": ["r2"],
    });
    let texto = llenar_consentimiento(
        "Yo, {{paciente}}, acepto.",
        &BTreeMap::from([("paciente".to_owned(), "Ana Prueba".to_owned())]),
    );
    let aceptado = json!({ "texto": texto, "nombre": "Ana Prueba", "trazo": null });
    let expediente = Expediente {
        uid: uid.clone(),
        pacientes: vec![1],
        creado: FECHA.into(),
        llaves_abiertas: BTreeMap::from([(llave.key_id(), LlaveAbierta((*llave.llave()).into()))]),
        secciones: BTreeMap::from([("historia".to_owned(), seccion(None))]),
        historial: vec![seccion(Some("historia"))],
        notas: vec![firmada, nota(&uid_borrador, json!({ "motivo": "Borrador" }))?],
        adjuntos: vec![suelto, de_nota, de_anexo],
        pruebas: vec![Prueba {
            uid: uid_prueba.clone(),
            prueba: 9,
            version_prueba: 1,
            sobre: Bytes(llave.cifrar_json(Parte::Resultado { uid: &uid_prueba }, &resultado)?),
            con_alerta: true,
            origen: "sesion".into(),
            autor: 1,
            fecha: FECHA.into(),
            adjunto: None,
            cita: None,
            extra: Nada::new(),
        }],
        consentimientos: vec![Consentimiento {
            uid: uid_consentimiento.clone(),
            tipo: "tratamiento".into(),
            metodo: "sesion".into(),
            plantilla_version: Some(12),
            texto_sha256: sha256_del_texto(&texto),
            sobre: Bytes(llave.cifrar_json(Parte::Consentimiento { uid: &uid_consentimiento }, &aceptado)?),
            adjunto: None,
            autor: 1,
            firmado: FECHA.into(),
            revocado: None,
            ip: None,
            user_agent: String::new(),
            extra: Nada::new(),
        }],
        tareas: vec![Tarea {
            uid: uid_tarea.clone(),
            autor: 1,
            paciente: Some(1),
            rev: 1,
            sobre: Bytes(
                llave.cifrar(Parte::Tarea { uid: &uid_tarea, rev: 1 }, "Registro de sueño".as_bytes()),
            ),
            fecha_limite: None,
            estado: "pendiente".into(),
            enviar_al_paciente: false,
            actualizada: FECHA.into(),
            extra: Nada::new(),
        }],
        extra: Nada::new(),
    };

    let cita = Uid::nuevo();
    let mut capa_a = json!({
        "pacientes": [{
            "id": 1, "nombres": "Ana", "apellidos": "Prueba", "telefono": "55 0000 0001", "alta": FECHA,
            "ultima_atencion": null, "archivado": null,
        }],
        "tipos": [{
            "id": 3, "nombre": "Sesión", "duracion": 50, "precio": "800.00", "color": "#336699",
            "modalidad": "presencial", "activo": true, "prueba": null,
        }],
        "citas": [{
            "uid": cita, "terapeuta": 1, "paciente": 1, "tipo": 3, "sala": 4, "inicio": FECHA,
            "fin": "2026-11-20T18:50:00Z", "estado": "completada", "precio": "800.00",
        }],
        "pagos": [{
            "uid": Uid::nuevo(), "numero": 1, "monto": "800.00", "tipo": "pago", "metodo": "efectivo",
            "pagado": FECHA, "cita": cita,
        }],
        "gastos": [{
            "uid": Uid::nuevo(), "concepto": "Renta sintética", "categoria": "renta", "monto": "1200.50",
            "fecha": "2026-11-01",
        }],
        "salas": [{ "id": 4, "nombre": "Sala 1", "consultorio": "Centro" }],
        "personas": [{ "id": 1, "nombre": "Mariana Sintética", "cedula": "1234567" }],
        "plantillas": [{
            "id": 11, "plantilla": 7, "clave": "sesion", "tipo": "nota", "version": 1, "propia": true,
            "fuente": "clave: sesion",
        }],
        "yo": 1,
    });
    capa_a["personas"][0]["firma_publica"] = serde_json::to_value(publica())?;
    let manifiesto =
        json!({ "app": "lite", "organizacion": "Consultorio Sintético", "exporto": "Mariana Sintética" });
    let contenido = Contenido {
        manifiesto: manifiesto.as_object().ok_or("manifiesto")?.clone(),
        capa_a: serde_json::from_value(capa_a)?,
        expedientes: vec![expediente],
        adjuntos,
        plantillas: BTreeMap::from([("7-1".to_owned(), plantilla)]),
        otras: BTreeMap::new(),
    };
    let datos = contenido.escribir(FRASE, Costo { ops: 1, mem: 8192 })?;
    std::fs::write(concat!(env!("CARGO_MANIFEST_DIR"), "/tests/muestras/de-lite.monali"), datos)?;
    Ok(())
}
