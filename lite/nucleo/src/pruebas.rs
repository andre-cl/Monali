//! Lo que comparten las pruebas: los vectores de `spec/` y sus formatos.

use base64::prelude::*;
use serde_json::Value;

pub fn cripto() -> Value {
    serde_json::from_str(include_str!("../../../spec/crypto-vectors.json")).unwrap()
}

pub fn expediente() -> Value {
    serde_json::from_str(include_str!("../../../spec/record-client-vectors.json")).unwrap()
}

pub fn texto(v: &Value) -> &str {
    v.as_str().unwrap()
}

pub fn hex(v: &Value) -> Vec<u8> {
    let s = texto(v);
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
}

pub fn b64(v: &Value) -> Vec<u8> {
    BASE64_URL_SAFE_NO_PAD.decode(texto(v)).unwrap()
}

pub fn fija<const N: usize>(v: &Value) -> [u8; N] {
    hex(v).try_into().unwrap()
}

pub fn lista(v: &Value) -> &Vec<Value> {
    let l = v.as_array().unwrap();
    assert!(!l.is_empty());
    l
}

/// Falla si `v` trae algo que ninguna prueba de Rust mira: hay que cubrirlo y agregarlo aquí.
fn solo(v: &Value, conocidas: &str) {
    let mut esperadas: Vec<_> = conocidas.split(' ').collect();
    esperadas.sort_unstable();
    let mut claves: Vec<_> = v.as_object().unwrap().keys().map(String::as_str).collect();
    claves.sort_unstable();
    assert_eq!(claves, esperadas);
}

#[test]
fn ninguna_seccion_de_los_vectores_de_cifrado_queda_sin_cubrir() {
    let v = cripto();
    solo(&v, "_comment version kdf aead signing recovery sealed errors");
    assert_eq!(v["version"], 1);
    for (seccion, claves) in [
        ("kdf", "password salt ops mem master access_key wrap_key"),
        ("aead", "key key_id nonce context plaintext envelope"),
        ("recovery", "key text qr verifier accepted_inputs"),
        ("sealed", "public_key secret_key key_id plaintext envelope"),
    ] {
        lista(&v[seccion]).iter().for_each(|caso| solo(caso, claves));
    }
    for firma in lista(&v["signing"]) {
        solo(
            firma,
            "private_key sign_public fingerprint possession_signature public_key_signature grant note \
             attachment note_v2",
        );
        solo(&firma["grant"], "key_id recipient envelope message signature");
        solo(&firma["note"], "record_uid note_uid rev envelope message signature");
        solo(&firma["attachment"], "record_uid note_uid attachment_uid meta content message signature");
        solo(&firma["note_v2"], "attachments message signature");
    }
    for error in lista(&v["errors"]) {
        solo(
            error,
            match texto(&error["op"]) {
                "decrypt" => "op key context envelope code",
                _ => "op public_key secret_key envelope code",
            },
        );
    }
}

#[test]
fn ninguna_seccion_de_los_vectores_del_expediente_queda_sin_cubrir() {
    let v = expediente();
    solo(
        &v,
        "_comment key key_id record_uid section note addendum task attachment note_attachment \
         addendum_attachment result remote_result consent remote_consent check_note",
    );
    for (seccion, claves) in [
        ("section", "section version data sobre"),
        ("note", "note_uid rev data sobre"),
        ("addendum", "note_uid uid text sobre"),
        ("task", "uid rev sobre text"),
        ("attachment", "uid meta_data meta content_plain content"),
        ("note_attachment", "uid note_uid addendum_uid parent content"),
        ("addendum_attachment", "uid note_uid addendum_uid parent content"),
        ("result", "uid data sobre prueba version_prueba con_alerta"),
        ("remote_result", "link_uid key_id public uid data sobre con_alerta"),
        ("consent", "uid template values text sha256 data sobre"),
        ("remote_consent", "link_uid key_id data uid sobre texto_sha256"),
        ("check_note", "definition cases"),
    ] {
        solo(&v[seccion], claves);
    }
    for caso in lista(&v["check_note"]["cases"]) {
        solo(
            caso,
            if caso.get("error").is_some() { "values complete error" } else { "values complete alerts" },
        );
    }
}
