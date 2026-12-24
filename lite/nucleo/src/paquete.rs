//! El archivo `.monali`, byte a byte igual que `frontend/src/export/paquete.ts`.
//!
//! `MAGIC(16, el último byte es la versión) | sal(16) | ops u64 | mem u64 | cabecera del flujo(24)
//! | trozos de 64 KiB (+17), el último marcado`
//!
//! Cada trozo lleva como datos asociados los 48 bytes de antes de la cabecera. Dentro van entradas
//! `largo u32 | nombre | largo u64 | datos` y al final `manifest.json`, con el sha256 de cada una.
//!
//! shortcut: el archivo entero va en memoria, como en Monali; si los adjuntos llegan a varios GB,
//! leer y escribir por trozos.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use zeroize::Zeroizing;

use crate::llaves::{self, Costo, hex};
use crate::sodio::{self, CABECERA_FLUJO, ETIQUETA_FLUJO, Flujo, SAL};
use crate::{Error, Resultado};

const VERSION: u8 = 1;
const MAGIC: &[u8; 15] = b"MONALI-PAQUETE\0";
const PREFIJO: usize = MAGIC.len() + 1 + SAL + 8 + 8;
const TROZO: usize = 64 * 1024;
const FORMATO: &str = "monali-paquete";
const MANIFIESTO: &str = "manifest.json";
// Un archivo armado a mano no debe poder pedir gigas de memoria.
pub(crate) const OPS: std::ops::RangeInclusive<u64> = 1..=16;
pub(crate) const MEM: std::ops::RangeInclusive<u64> = 8192..=1024 * 1024 * 1024;

const ALTERADO: Error = Error::Paquete("alterado");

#[derive(Serialize, Deserialize)]
struct Manifiesto {
    formato: String,
    version: u8,
    creado: String,
    archivos: BTreeMap<String, Archivo>,
    #[serde(flatten)]
    extra: Map<String, Value>,
}

#[derive(PartialEq, Serialize, Deserialize)]
struct Archivo {
    sha256: String,
    bytes: u64,
}

impl Archivo {
    fn de(datos: &[u8]) -> Self {
        Self { sha256: hex(&sodio::sha256(datos)), bytes: datos.len() as u64 }
    }
}

/// Un paquete ya descifrado y comprobado. Sin `Debug`: trae las llaves de los expedientes.
pub struct Paquete {
    pub creado: String,
    /// Lo demás del manifiesto: versión de la app, organización, quién exportó y conteos.
    pub extra: Map<String, Value>,
    pub entradas: BTreeMap<String, Zeroizing<Vec<u8>>>,
}

/// Escribe el paquete. Las entradas van en el orden dado; no puede haber dos con el mismo nombre.
pub fn cifrar(
    entradas: &[(&str, &[u8])],
    extra: Map<String, Value>,
    frase: &str,
    costo: Costo,
) -> Resultado<Vec<u8>> {
    if !OPS.contains(&costo.ops.into()) || !MEM.contains(&costo.mem.into()) {
        return Err(Error::Cripto("kdf")); // nadie podría abrirlo
    }
    let archivos: BTreeMap<_, _> = entradas.iter().map(|(n, d)| ((*n).to_owned(), Archivo::de(d))).collect();
    if archivos.len() != entradas.len() || archivos.contains_key(MANIFIESTO) {
        return Err(Error::Paquete("repetida"));
    }
    let creado = format!("{:.3}", jiff::Timestamp::now());
    let mut manifiesto = Manifiesto { formato: FORMATO.into(), version: VERSION, creado, archivos, extra };
    // Los campos propios ganan, como en Monali: una clave repetida en el JSON sería ambigua.
    manifiesto.extra.retain(|k, _| !["formato", "version", "creado", "archivos"].contains(&k.as_str()));
    let manifiesto = json(&manifiesto)?;

    let sal = llaves::sal();
    let (ops, mem) = (u64::from(costo.ops).to_le_bytes(), u64::from(costo.mem).to_le_bytes());
    let prefijo = [&MAGIC[..], &[VERSION], &sal, &ops, &mem].concat();
    let (mut flujo, cabecera) = Flujo::cifrar(&*llaves::maestra(frase, &sal, costo)?);
    let mut out = [&prefijo[..], &cabecera].concat();
    let mut trozo = Zeroizing::new(Vec::with_capacity(TROZO));
    // Un trozo lleno espera a que llegue algo más: el último, aunque esté lleno, va marcado.
    let mut agregar = |mut datos: &[u8]| {
        while !datos.is_empty() {
            if trozo.len() == TROZO {
                out.extend(flujo.empujar(&trozo, &prefijo, false));
                trozo.clear();
            }
            let (cabe, resto) = datos.split_at(datos.len().min(TROZO - trozo.len()));
            trozo.extend_from_slice(cabe);
            datos = resto;
        }
    };
    for (nombre, datos) in entradas.iter().copied().chain([(MANIFIESTO, &manifiesto[..])]) {
        agregar(&(nombre.len() as u32).to_le_bytes());
        agregar(nombre.as_bytes());
        agregar(&(datos.len() as u64).to_le_bytes());
        agregar(datos);
    }
    out.extend(flujo.empujar(&trozo, &prefijo, true));
    Ok(out)
}

/// Abre y comprueba un paquete completo, o dice por qué no: `formato`, `version`, `frase` o
/// `alterado`. Nunca devuelve una parte.
pub fn abrir(datos: &[u8], frase: &str) -> Resultado<Paquete> {
    let formato = || Error::Paquete("formato");
    let (prefijo, resto) = datos.split_first_chunk::<PREFIJO>().ok_or_else(formato)?;
    let (cabecera, mut resto) = resto.split_first_chunk::<CABECERA_FLUJO>().ok_or_else(formato)?;
    if !prefijo.starts_with(MAGIC) {
        return Err(formato());
    }
    if prefijo[MAGIC.len()] != VERSION {
        return Err(Error::Paquete("version"));
    }
    let sal: [u8; SAL] = std::array::from_fn(|i| prefijo[16 + i]);
    let numero = |desde: usize| u64::from_le_bytes(std::array::from_fn(|i| prefijo[desde + i]));
    let (ops, mem) = (numero(32), numero(40));
    if !OPS.contains(&ops) || !MEM.contains(&mem) {
        return Err(formato());
    }
    let costo = Costo { ops: ops as u32, mem: mem as u32 }; // caben: ya están dentro de los límites
    let mut flujo = Flujo::abrir(&*llaves::maestra(frase, &sal, costo)?, cabecera);

    // Reservado de una vez: si creciera, dejaría copias de las llaves en memoria.
    let mut claro = Zeroizing::new(Vec::with_capacity(resto.len()));
    // Si el primer trozo no abre, lo más probable es la frase; después, el archivo cambió.
    let mut error = Error::Paquete("frase");
    loop {
        if resto.is_empty() {
            return Err(ALTERADO); // cortado: nunca llegó el último trozo
        }
        let (trozo, sigue) = resto.split_at(resto.len().min(TROZO + ETIQUETA_FLUJO));
        let (texto, fin) = flujo.jalar(trozo, prefijo).ok_or(error)?;
        claro.extend_from_slice(&texto);
        (resto, error) = (sigue, ALTERADO);
        if fin {
            break;
        }
    }
    if !resto.is_empty() {
        return Err(ALTERADO);
    }
    comprobar(&claro).ok_or(ALTERADO)
}

/// Las entradas, si cuadran exactamente con el manifiesto.
fn comprobar(mut resto: &[u8]) -> Option<Paquete> {
    fn tomar<'a>(resto: &mut &'a [u8], largo: usize) -> Option<&'a [u8]> {
        let (datos, sigue) = resto.split_at_checked(largo)?;
        *resto = sigue;
        Some(datos)
    }
    let mut entradas = BTreeMap::new();
    let mut ultima = String::new();
    while !resto.is_empty() {
        let largo = u32::from_le_bytes(tomar(&mut resto, 4)?.try_into().ok()?);
        let nombre = str::from_utf8(tomar(&mut resto, largo.try_into().ok()?)?).ok()?;
        let largo = u64::from_le_bytes(tomar(&mut resto, 8)?.try_into().ok()?);
        let datos = tomar(&mut resto, largo.try_into().ok()?)?;
        nombre.clone_into(&mut ultima);
        if entradas.insert(ultima.clone(), Zeroizing::new(datos.to_vec())).is_some() {
            return None;
        }
    }
    let manifiesto = entradas.remove(MANIFIESTO).filter(|_| ultima == MANIFIESTO)?;
    let Manifiesto { formato, version, creado, archivos, extra } =
        serde_json::from_slice(&manifiesto).ok()?;
    let cuadra = formato == FORMATO
        && version == VERSION
        && archivos.len() == entradas.len()
        && entradas.iter().all(|(nombre, datos)| archivos.get(nombre) == Some(&Archivo::de(datos)));
    cuadra.then_some(Paquete { creado, extra, entradas })
}

/// JSON en un búfer que no crece: si creciera, dejaría copias de las llaves en memoria.
pub(crate) fn json(datos: &impl Serialize) -> Resultado<Zeroizing<Vec<u8>>> {
    let mut lugar = 64 * 1024;
    loop {
        let mut out = Zeroizing::new(vec![0; lugar]);
        let mut libre = &mut out[..];
        match serde_json::to_writer(&mut libre, datos) {
            Ok(()) => {
                let usado = lugar - libre.len();
                out.truncate(usado);
                return Ok(out);
            }
            Err(e) if e.is_io() => lugar *= 2, // no cupo
            Err(_) => return Err(Error::Paquete("json")),
        }
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    const FRASE: &str = "una frase sintética para el paquete";
    const BARATO: Costo = Costo { ops: 1, mem: 8192 };
    const PRIMERO: usize = PREFIJO + CABECERA_FLUJO; // donde empieza el primer trozo

    fn codigo(datos: &[u8]) -> &'static str {
        abrir(datos, FRASE).err().map_or("sin error", |e| e.codigo())
    }

    fn hacer(entradas: &[(&str, &[u8])]) -> Vec<u8> {
        cifrar(entradas, Map::new(), FRASE, BARATO).unwrap()
    }

    fn cambiado(datos: &[u8], donde: usize, por: &[u8]) -> Vec<u8> {
        let mut datos = datos.to_vec();
        datos[donde..donde + por.len()].copy_from_slice(por);
        datos
    }

    /// Un paquete con lo de adentro escrito a mano, bien cifrado.
    fn con_interior(claro: &[u8]) -> Vec<u8> {
        let base = hacer(&[]);
        let llave = llaves::maestra(FRASE, base[16..32].try_into().unwrap(), BARATO).unwrap();
        let (mut flujo, cabecera) = Flujo::cifrar(&llave);
        let trozo = flujo.empujar(claro, &base[..PREFIJO], true);
        [&base[..PREFIJO], &cabecera, &trozo].concat()
    }

    fn marco(nombre: &[u8], datos: &[u8]) -> Vec<u8> {
        let (n, d) = ((nombre.len() as u32).to_le_bytes(), (datos.len() as u64).to_le_bytes());
        [&n, nombre, &d, datos].concat()
    }

    fn manifiesto(archivos: Value) -> Value {
        json!({ "formato": FORMATO, "version": 1, "creado": "x", "archivos": archivos })
    }

    #[test]
    fn ida_y_vuelta_con_cualquier_tamano_de_trozo() {
        let grande = vec![7u8; 3 * TROZO];
        for largo in [0, 1, 1000, TROZO - 1, TROZO, TROZO + 1, 3 * TROZO] {
            let extra = json!({ "exporto": "Quien Sintético", "formato": "otro", "creado": "ayer" });
            let extra = extra.as_object().unwrap().clone();
            let entradas: [(&str, &[u8]); 2] = [("z/ñ", &grande[..largo]), ("a", b"")];
            let datos = cifrar(&entradas, extra, FRASE, BARATO).unwrap();
            let p = abrir(&datos, FRASE).unwrap();
            assert_eq!(p.entradas.len(), 2);
            assert!(*p.entradas["z/ñ"] == grande[..largo] && p.entradas["a"].is_empty());
            assert_eq!(Value::Object(p.extra), json!({ "exporto": "Quien Sintético" }));
            assert!(p.creado.ends_with('Z') && p.creado.len() == 24, "{}", p.creado);
        }
    }

    #[test]
    fn el_ultimo_trozo_puede_ir_lleno() {
        // El manifiesto mide lo mismo mientras el largo tenga los mismos dígitos.
        let de = |largo: usize| hacer(&[("a", &vec![0; largo])]).len() - PRIMERO;
        let sobra = de(60_000) - ETIQUETA_FLUJO - 60_000;
        let exacto = TROZO - sobra;
        assert_eq!(de(exacto), TROZO + ETIQUETA_FLUJO, "un solo trozo");
        assert_eq!(de(exacto + 1), TROZO + 1 + 2 * ETIQUETA_FLUJO, "dos");
        for largo in [exacto, exacto + 1] {
            assert_eq!(codigo(&hacer(&[("a", &vec![0; largo])])), "sin error");
        }
    }

    #[test]
    fn un_byte_cambiado_en_cualquier_parte_da_su_error() {
        let datos = hacer(&[("a", b"hola")]);
        for i in 0..datos.len() {
            let esperado = match i {
                0..15 => "formato",
                15 => "version",
                // Unos valores quedan fuera de los límites y otros dan otra llave.
                32..48 => ["formato", "frase"][usize::from(matches!(i, 40..44))],
                _ => "frase",
            };
            assert_eq!(codigo(&cambiado(&datos, i, &[datos[i] ^ 1])), esperado, "byte {i}");
        }
    }

    #[test]
    fn un_byte_cambiado_despues_del_primer_trozo_es_alterado() {
        let datos = hacer(&[("a", &vec![1; 2 * TROZO])]);
        let segundo = PRIMERO + TROZO + ETIQUETA_FLUJO;
        let tercero = segundo + TROZO + ETIQUETA_FLUJO;
        assert!(datos.len() > tercero);
        let bordes = (segundo..segundo + 20).chain(tercero - 20..datos.len());
        for i in bordes.chain((segundo..tercero).step_by(997)) {
            assert_eq!(codigo(&cambiado(&datos, i, &[datos[i] ^ 0x80])), "alterado", "byte {i}");
        }
        for i in (PRIMERO..PRIMERO + 20).chain(segundo - 20..segundo).chain((PRIMERO..segundo).step_by(997)) {
            assert_eq!(codigo(&cambiado(&datos, i, &[datos[i] ^ 0x80])), "frase", "byte {i}");
        }
        // Dos trozos cambiados de lugar tampoco pasan.
        let (a, b) = (&datos[PRIMERO..segundo], &datos[segundo..tercero]);
        assert_eq!(codigo(&[&datos[..PRIMERO], b, a, &datos[tercero..]].concat()), "frase");
        assert_eq!(codigo(&[&datos[..segundo], &datos[tercero..]].concat()), "alterado");
    }

    #[test]
    fn cortado_o_con_bytes_de_mas_da_su_error() {
        let datos = hacer(&[("a", b"hola")]);
        for largo in 0..datos.len() {
            let esperado = match largo {
                0..PRIMERO => "formato",
                PRIMERO => "alterado",
                _ => "frase", // el primer trozo, incompleto
            };
            assert_eq!(codigo(&datos[..largo]), esperado, "{largo} bytes");
        }
        let datos = hacer(&[("a", &vec![1; 2 * TROZO])]);
        let segundo = PRIMERO + TROZO + ETIQUETA_FLUJO;
        let tercero = segundo + TROZO + ETIQUETA_FLUJO;
        for largo in [segundo, segundo + 1, tercero - 1, tercero, tercero + 1, datos.len() - 1] {
            assert_eq!(codigo(&datos[..largo]), "alterado", "{largo} bytes");
        }
        for sobra in [1, ETIQUETA_FLUJO, TROZO, 2 * TROZO] {
            assert_eq!(codigo(&[&datos[..], &vec![0; sobra]].concat()), "alterado", "{sobra} de más");
        }
        // También cuando el último trozo va lleno y lo que sobra empieza justo después.
        let sobra = hacer(&[("a", &vec![0; 60_000])]).len() - PRIMERO - ETIQUETA_FLUJO - 60_000;
        let lleno = hacer(&[("a", &vec![0; TROZO - sobra])]);
        assert_eq!(codigo(&[&lleno[..], b"x"].concat()), "alterado");
    }

    #[test]
    fn otra_frase_u_otro_formato() {
        let datos = hacer(&[]);
        assert_eq!(abrir(&datos, "otra frase").err().unwrap().codigo(), "frase");
        assert_eq!(codigo(&[b"PK\x03\x04", &datos[4..]].concat()), "formato");
        // La misma frase tecleada con acentos separados abre igual.
        assert!(abrir(&datos, &FRASE.replace('é', "e\u{301}")).is_ok());
    }

    #[test]
    fn un_costo_desmedido_se_rechaza_sin_derivar() {
        let datos = hacer(&[]);
        let con = |ops: u64, mem: u64| {
            codigo(&cambiado(&datos, 32, &[ops.to_le_bytes(), mem.to_le_bytes()].concat()))
        };
        // Si intentara derivar, el error sería «kdf» (no alcanza la memoria) o «frase» (otra llave).
        const GIB: u64 = 1024 * 1024 * 1024;
        for (ops, mem) in [
            (1, 100 * GIB),
            (1, GIB + 1),
            (1, u64::MAX),
            (1, 1 << 32 | 8192),
            (1, 8191),
            (0, 8192),
            (17, 8192),
            (1 << 32 | 1, 8192),
            (u64::MAX, u64::MAX),
        ] {
            assert_eq!(con(ops, mem), "formato", "{ops} pasadas, {mem} bytes");
        }
        assert_eq!(con(16, 8192), "frase");
        for costo in [Costo { ops: 17, mem: 8192 }, Costo { ops: 1, mem: 8191 }] {
            assert_eq!(cifrar(&[], Map::new(), FRASE, costo).unwrap_err().codigo(), "kdf");
        }
    }

    #[test]
    fn no_escribe_dos_entradas_con_el_mismo_nombre() {
        for entradas in [&[("a", &b""[..]), ("a", b"")][..], &[(MANIFIESTO, b"{}")]] {
            assert_eq!(cifrar(entradas, Map::new(), FRASE, BARATO).unwrap_err().codigo(), "repetida");
        }
    }

    #[test]
    fn un_interior_hostil_es_alterado_y_no_causa_panico() {
        let archivo = |datos: &[u8]| serde_json::to_value(Archivo::de(datos)).unwrap();
        let con = |archivos| marco(MANIFIESTO.as_bytes(), manifiesto(archivos).to_string().as_bytes());
        let bueno = con(json!({ "a": archivo(b"x") }));
        let a = marco(b"a", b"x");
        assert_eq!(codigo(&con_interior(&[&a[..], &bueno].concat())), "sin error");

        let largo_enorme = [&1u32.to_le_bytes()[..], b"a", &u64::MAX.to_le_bytes()].concat();
        let otra_version = manifiesto(json!({})).to_string().replace(":1", ":2");
        let casos: Vec<(&str, Vec<u8>)> = vec![
            ("vacío", vec![]),
            ("largo del nombre cortado", vec![1, 0]),
            ("nombre más largo que el archivo", u32::MAX.to_le_bytes().to_vec()),
            ("largo de los datos cortado", [&1u32.to_le_bytes()[..], b"a", &[0; 7]].concat()),
            ("datos más largos que el archivo", largo_enorme),
            ("nombre que no es UTF-8", [marco(b"\xff", b""), con(json!({}))].concat()),
            ("dos con el mismo nombre", [&a[..], &a, &bueno].concat()),
            ("sin manifiesto", a.clone()),
            ("el manifiesto no va al final", [&bueno[..], &a].concat()),
            ("manifiesto que no es JSON", marco(MANIFIESTO.as_bytes(), b"{")),
            ("manifiesto de otra versión", marco(MANIFIESTO.as_bytes(), otra_version.as_bytes())),
            ("falta una entrada", bueno.clone()),
            ("sobra una entrada", [&a[..], &con(json!({}))].concat()),
            ("otro contenido", [&marco(b"a", b"y")[..], &bueno].concat()),
            ("otro nombre", [&marco(b"b", b"x")[..], &bueno].concat()),
        ];
        for (caso, claro) in casos {
            assert_eq!(codigo(&con_interior(&claro)), "alterado", "{caso}");
        }
    }

    #[test]
    fn el_json_no_crece_y_avisa_si_no_se_puede_escribir() {
        let largo = "x".repeat(200_000);
        assert!(json(&largo).unwrap().len() == largo.len() + 2);
        assert_eq!(json(&BTreeMap::from([(vec![1], 1)])).unwrap_err().codigo(), "json");
    }
}
