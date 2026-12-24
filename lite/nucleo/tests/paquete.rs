//! Lite lee lo que exporta Monali y lo vuelve a escribir sin perder nada. Los paquetes de
//! `muestras/` son sintéticos: `de-monali` lo escribió `frontend/src/export/lite.test.ts` con el
//! código de Monali y `de-lite`, `examples/muestra.rs`. Se regeneran con `make lite-muestras`.

use std::collections::BTreeMap;

use monali_nucleo::contenido::{Bytes, Contenido, Expediente};
use monali_nucleo::expediente::{Parte, sha256_del_texto};
use monali_nucleo::identidad::{AdjuntoFirmado, Firma, NotaFirmada};
use monali_nucleo::llaves::Costo;
use monali_nucleo::paquete::{self, Paquete};
use serde_json::{Map, Value, json};

const FRASE: &str = "muestra sintética sin datos reales";
const BARATO: Costo = Costo { ops: 1, mem: 8192 };

fn muestra(nombre: &str) -> Vec<u8> {
    std::fs::read(format!("{}/tests/muestras/{nombre}.monali", env!("CARGO_MANIFEST_DIR"))).unwrap()
}

fn fija<const N: usize>(b: &Option<Bytes>) -> [u8; N] {
    b.as_ref().unwrap().0.as_slice().try_into().unwrap()
}

/// Las secciones, notas, anexos, resultados, consentimientos y tareas, ya abiertos.
fn abrir_todo(e: &Expediente) -> Value {
    let llave = |sobre: &Bytes| e.llave_de(&sobre.0).unwrap().unwrap();
    let json =
        |parte: Parte<'_>, sobre: &Bytes| -> Value { llave(sobre).abrir_json(parte, &sobre.0).unwrap() };
    let texto = |parte: Parte<'_>, sobre: &Bytes| {
        String::from_utf8(llave(sobre).abrir(parte, &sobre.0).unwrap().to_vec()).unwrap()
    };
    let de_sesion_o_link = |remoto: bool, parte: Parte<'_>, sobre: &Bytes| {
        if remoto { llave(sobre).abrir_remoto(parte, &sobre.0).unwrap().into() } else { json(parte, sobre) }
    };
    json!({
        "secciones": e.historial.iter().map(|s| {
            json(Parte::Seccion { nombre: s.seccion.as_ref().unwrap(), version: s.version }, &s.sobre)
        }).collect::<Vec<_>>(),
        "notas": e.notas.iter().map(|n| {
            json(Parte::Nota { uid: &n.uid, rev: n.rev }, &n.sobre)["campos"].take()
        }).collect::<Vec<_>>(),
        "anexos": e.notas.iter().flat_map(|n| n.anexos.iter().map(|a| {
            texto(Parte::Anexo { nota: &n.uid, uid: &a.uid }, &a.sobre)
        })).collect::<Vec<_>>(),
        "puntajes": e.pruebas.iter().map(|p| {
            de_sesion_o_link(p.origen == "remota", Parte::Resultado { uid: &p.uid }, &p.sobre)["puntajes"]["total"]["puntaje"].take()
        }).collect::<Vec<_>>(),
        "consentimientos": e.consentimientos.iter().map(|c| {
            let datos = de_sesion_o_link(c.metodo == "link", Parte::Consentimiento { uid: &c.uid }, &c.sobre);
            assert_eq!(sha256_del_texto(datos["texto"].as_str().unwrap()), c.texto_sha256);
            datos
        }).collect::<Vec<_>>(),
        "tareas": e.tareas.iter().map(|t| texto(Parte::Tarea { uid: &t.uid, rev: t.rev }, &t.sobre)).collect::<Vec<_>>(),
    })
}

/// Todas las firmas del expediente, con la pública de su autor.
fn verificar_firmas(c: &Contenido, e: &Expediente) {
    let publica = |autor: i64| fija(&c.capa_a.personas.iter().find(|p| p.id == autor).unwrap().firma_publica);
    for n in e.notas.iter().filter(|n| n.firmada) {
        let firmas: Vec<Firma> = n.adjuntos.iter().map(|a| fija(&a.firma)).collect();
        let adjuntos: Vec<_> = n.adjuntos.iter().map(|a| &a.uid).zip(firmas.iter().map(Some)).collect();
        let nota = NotaFirmada {
            expediente: &e.uid,
            nota: &n.uid,
            rev: n.rev,
            sobre: &n.sobre.0,
            adjuntos: &adjuntos,
        };
        assert!(nota.verifica(&publica(n.autor), &fija(&n.firma_autor)));
        let otra = NotaFirmada { sobre: b"otro", ..nota };
        assert!(!otra.verifica(&publica(n.autor), &fija(&n.firma_autor)));
    }
    for a in &e.adjuntos {
        let contenido = &c.adjuntos[&a.uid];
        assert_eq!(contenido.len() as u64, a.tamano);
        let firmado = AdjuntoFirmado {
            expediente: &e.uid,
            nota: a.nota.as_ref(),
            anexo: a.anexo.as_ref(),
            adjunto: &a.uid,
            meta: &a.meta.0,
            contenido,
        };
        assert!(firmado.verifica(&publica(a.autor), &fija(&a.firma)));
        let llave = e.llave_de(contenido).unwrap().unwrap();
        let meta: Value =
            llave.abrir_json(Parte::AdjuntoMeta { uid: &a.uid, de: a.padre() }, &a.meta.0).unwrap();
        assert_eq!(meta, json!({ "nombre": "estudio sintético.pdf", "tipo": "application/pdf" }));
        let claro = llave.abrir(Parte::AdjuntoContenido { uid: &a.uid, de: a.padre() }, contenido).unwrap();
        assert!(claro.starts_with("%PDF-1.4 sintético".as_bytes()));
    }
}

#[test]
fn lite_abre_un_paquete_de_monali() {
    let c = Contenido::leer(&muestra("de-monali"), FRASE).unwrap();
    assert_eq!(c.manifiesto["organizacion"], "Consultorio Sintético");
    let (paciente, cita) = (&c.capa_a.pacientes[0], &c.capa_a.citas[0]);
    assert_eq!((paciente.nombres.as_str(), &paciente.extra["telefono"]), ("Ana", &json!("55 0000 0001")));
    assert_eq!((cita.sala, cita.precio.as_deref()), (Some(4), Some("800.00")));
    assert_eq!((c.expedientes.len(), c.adjuntos.len(), c.otras.len()), (2, 3, 0));

    let [completo, cerrado] = &c.expedientes[..] else { panic!("dos expedientes") };
    let aceptado = json!({ "texto": "Yo, Ana Prueba, acepto.", "nombre": "Ana Prueba", "trazo": null });
    assert_eq!(
        abrir_todo(completo),
        json!({
            "secciones": [{ "motivo": "Versión 1" }, { "motivo": "Versión 2" }],
            "notas": [
                { "motivo": "Durmió **mejor**", "horas": 4.5 },
                { "motivo": "Nota de antes" },
                { "motivo": "Borrador" },
            ],
            "anexos": ["Aclaración sintética"],
            "puntajes": [3, 3],
            "consentimientos": [aceptado, aceptado],
            "tareas": ["Registro de sueño"],
        })
    );
    verificar_firmas(&c, completo);
    // Un expediente que quien exportó no podía abrir llega sin llaves, no desaparece.
    assert!(cerrado.llaves_abiertas.is_empty());
    assert!(cerrado.llave_de(&completo.notas[0].sobre.0).unwrap().is_none());

    let plantilla = &c.plantillas["7-1"];
    let valores = json!({ "motivo": "x", "horas": 4.5 });
    assert_eq!(plantilla.revisar(valores.as_object().unwrap(), true), Ok(vec!["horas"]));
}

#[test]
fn lite_abre_el_suyo() {
    let c = Contenido::leer(&muestra("de-lite"), FRASE).unwrap();
    let [e] = &c.expedientes[..] else { panic!("un expediente") };
    assert_eq!(abrir_todo(e)["anexos"], json!(["Aclaración sintética"]));
    verificar_firmas(&c, e);
}

#[test]
fn las_muestras_alteradas_no_abren() {
    for nombre in ["de-monali", "de-lite"] {
        let bueno = muestra(nombre);
        let codigo = |datos: &[u8], frase| Contenido::leer(datos, frase).err().unwrap().codigo();
        assert_eq!(codigo(&bueno, "otra frase"), "frase");
        assert_eq!(codigo(&bueno[..bueno.len() - 1], FRASE), "alterado");
        assert_eq!(codigo(&[&bueno[..], b"x"].concat(), FRASE), "alterado");
        let mut cambiado = bueno;
        *cambiado.last_mut().unwrap() ^= 1;
        assert_eq!(codigo(&cambiado, FRASE), "alterado");
    }
}

/// Las entradas de un paquete, con el JSON ya leído para comparar sin importar el orden.
fn entradas(p: &Paquete) -> BTreeMap<String, Value> {
    let leer = |(n, d): (&String, _)| {
        let d: &[u8] = d;
        let valor = if n.ends_with(".json") { serde_json::from_slice(d).unwrap() } else { json!(d) };
        (n.clone(), valor)
    };
    p.entradas.iter().map(|(n, d)| (n, &d[..])).map(leer).collect()
}

/// Agrega a cada objeto un campo que Lite no conoce, menos donde las claves son datos.
fn agregar_desconocido(v: &mut Value, clave: &str) {
    match v {
        Value::Object(m) => {
            m.iter_mut().for_each(|(k, v)| agregar_desconocido(v, k));
            if !["llaves_abiertas", "secciones"].contains(&clave) {
                m.insert("de_otra_version".into(), json!({ "n": 0.1, "lista": [null, u64::MAX, "ñ"] }));
            }
        }
        Value::Array(l) => l.iter_mut().for_each(|v| agregar_desconocido(v, "")),
        _ => {}
    }
}

#[test]
fn leer_y_volver_a_escribir_no_pierde_nada_aunque_lite_no_lo_conozca() {
    let original = paquete::abrir(&muestra("de-monali"), FRASE).unwrap();
    let mut futuro = entradas(&original);
    let mut datos: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for (nombre, valor) in &mut futuro {
        datos.insert(nombre.clone(), original.entradas[nombre].to_vec());
        if nombre.ends_with(".json") {
            agregar_desconocido(valor, "");
            datos.insert(nombre.clone(), serde_json::to_vec(valor).unwrap());
        }
    }
    datos.insert("audios/uno".into(), vec![0, 159, 146, 150]);
    let lista: Vec<_> = datos.iter().map(|(n, d)| (n.as_str(), &d[..])).collect();
    let mut extra: Map<String, Value> = original.extra.clone();
    extra["conteos"]["audios"] = json!(1);
    let bytes = paquete::cifrar(&lista, extra.clone(), FRASE, BARATO).unwrap();

    let c = Contenido::leer(&bytes, FRASE).unwrap();
    assert_eq!(*c.otras["audios/uno"], [0, 159, 146, 150]);
    let vuelta = paquete::abrir(&c.escribir("otra frase", BARATO).unwrap(), "otra frase").unwrap();
    futuro.insert("audios/uno".into(), json!([0, 159, 146, 150]));
    let escrito = entradas(&vuelta);
    assert_eq!(escrito.keys().collect::<Vec<_>>(), futuro.keys().collect::<Vec<_>>());
    for (nombre, valor) in &futuro {
        assert!(escrito[nombre] == *valor, "{nombre} cambió");
    }
    assert_eq!(vuelta.extra, extra, "manifiesto y conteos");
}

/// La muestra de Monali con una entrada cambiada (o quitada, con `None`).
fn con_entrada(nombre: &str, cambio: Option<&[u8]>) -> Vec<u8> {
    let p = paquete::abrir(&muestra("de-monali"), FRASE).unwrap();
    let mut datos: BTreeMap<&str, &[u8]> = p.entradas.iter().map(|(n, d)| (n.as_str(), &d[..])).collect();
    match cambio {
        Some(d) => datos.insert(nombre, d),
        None => datos.remove(nombre),
    };
    paquete::cifrar(&datos.into_iter().collect::<Vec<_>>(), p.extra, FRASE, BARATO).unwrap()
}

#[test]
fn lo_que_no_se_puede_leer_dice_en_que_parte_esta() {
    let original = paquete::abrir(&muestra("de-monali"), FRASE).unwrap();
    let expediente = original.entradas.keys().find(|n| n.starts_with("expedientes/")).unwrap();
    let adjunto = original.entradas.keys().find(|n| n.starts_with("adjuntos/")).unwrap();
    let json: Value = serde_json::from_slice(&original.entradas[expediente]).unwrap();
    let con = |ruta: &str, valor: Value| {
        let mut json = json.clone();
        *json.pointer_mut(ruta).unwrap() = valor;
        serde_json::to_vec(&json).unwrap()
    };
    let id = json["llaves_abiertas"].as_object().unwrap().keys().next().unwrap().clone();
    let llave = |id: &str, llave: &str| con("/llaves_abiertas", json!({ id: llave }));
    let buena = json["llaves_abiertas"][&id].as_str().unwrap();
    let version = |v: &str| llave(&id.replace(":1", v), buena);
    let otro_uid = expediente.replace("-0000-", "-0001-");

    for (nombre, datos, parte) in [
        ("capa-a.json", b"{}".to_vec(), "capa-a"),
        ("plantillas/7-1.json", b"[".to_vec(), "plantillas"),
        ("plantillas/7-1.yaml", b"".to_vec(), "plantillas"),
        ("adjuntos/../../fuera", b"".to_vec(), "adjuntos"),
        ("expedientes/sin-extension", b"{}".to_vec(), "expedientes"),
        (otro_uid.as_str(), con("/version_llave", json!(1)), "expedientes"),
        (expediente, con("/uid", json!("../fuera")), "expedientes"),
        (expediente, con("/notas/0/uid", json!("a:b")), "expedientes"),
        (expediente, con("/notas/0/sobre", json!("no es base64")), "expedientes"),
        (expediente, con("/notas/0/rev", json!(-1)), "expedientes"),
        (expediente, llave(&id, ""), "expedientes"),
        (expediente, llave(&id, &format!("{buena}AAAA")), "expedientes"),
        (expediente, con("/llaves_abiertas", json!({ id.as_str(): 5 })), "expedientes"),
        (expediente, llave("rec:de-otro:1", buena), "expedientes"),
        (expediente, version(":0"), "expedientes"),
        (expediente, version(":01"), "expedientes"),
        (expediente, version(":99999999999"), "expedientes"),
    ] {
        match Contenido::leer(&con_entrada(nombre, Some(&datos)), FRASE).err() {
            Some(monali_nucleo::Error::Contenido(p)) => assert_eq!(p, parte, "{nombre}"),
            otro => panic!("{nombre}: {otro:?}"),
        }
    }
    for falta in ["capa-a.json", adjunto] {
        let error = Contenido::leer(&con_entrada(falta, None), FRASE).err().unwrap();
        assert_eq!(error.codigo(), "alterado", "sin {falta}");
    }
    assert_eq!(monali_nucleo::Error::Contenido("capa-a").to_string(), "contenido");
}

#[test]
fn no_escribe_lo_que_no_podria_volver_a_leer() {
    let mut c = Contenido::leer(&muestra("de-lite"), FRASE).unwrap();
    c.otras.insert("capa-a.json".into(), Vec::new().into());
    assert_eq!(c.escribir(FRASE, BARATO).unwrap_err().codigo(), "repetida");
}
