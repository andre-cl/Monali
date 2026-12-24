//! La llave de recuperación como texto y como QR, igual que `backend/apps/crypto/keys.py` y
//! `frontend/src/crypto/keys.ts` (`spec/crypto-vectors.json`). La base32 es solo codificación.

use zeroize::Zeroizing;

use crate::sodio::{LLAVE, Llave};
use crate::{Error, Resultado};

const QR: &str = "monali-recovery:v1:";
const ALFABETO: &[u8; 32] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"; // RFC 4648
const LETRAS: usize = (LLAVE * 8).div_ceil(5);

/// 52 letras en grupos de 4, para imprimir y teclear.
pub fn texto(llave: &Llave) -> Zeroizing<String> {
    let mut out = Zeroizing::new(String::with_capacity(LETRAS + LETRAS / 4));
    for i in 0..LETRAS {
        if i > 0 && i % 4 == 0 {
            out.push('-');
        }
        // Cinco bits desde el bit i * 5; después del último byte, ceros.
        let (byte, bit) = (i * 5 / 8, i * 5 % 8);
        let par = u16::from_be_bytes([llave[byte], llave.get(byte + 1).copied().unwrap_or(0)]);
        out.push(ALFABETO[usize::from(par >> (11 - bit) & 31)].into());
    }
    out
}

pub fn qr(llave: &Llave) -> Zeroizing<String> {
    let texto = texto(llave);
    let mut out = Zeroizing::new(String::with_capacity(QR.len() + texto.len()));
    out.push_str(QR);
    out.push_str(&texto);
    out
}

/// Lo que se tecleó o se leyó del QR. No importan mayúsculas, espacios ni guiones.
pub fn leer(texto: &str) -> Resultado<Zeroizing<Llave>> {
    let error = Error::Cripto("formato");
    let texto = texto.trim();
    let texto = texto.strip_prefix(QR).unwrap_or(texto);
    let mut llave = Zeroizing::new([0; LLAVE]);
    let mut letras = 0;
    for c in texto.chars().flat_map(char::to_uppercase).filter(|c| !c.is_whitespace() && *c != '-') {
        // Base32 no usa 0 ni 1: se corrigen las confusiones típicas con O e I.
        let c = match c {
            '0' => 'O',
            '1' => 'I',
            c => c,
        };
        let Some(valor) = ALFABETO.iter().position(|a| char::from(*a) == c) else { return Err(error) };
        if letras == LETRAS {
            return Err(error);
        }
        let (byte, bit) = (letras * 5 / 8, letras * 5 % 8);
        let [alto, bajo] = ((valor as u16) << (11 - bit)).to_be_bytes();
        llave[byte] |= alto;
        if let Some(siguiente) = llave.get_mut(byte + 1) {
            *siguiente |= bajo;
        }
        letras += 1;
    }
    if letras == LETRAS { Ok(llave) } else { Err(error) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::llaves::{hex, nueva, subllave};
    use crate::pruebas::{cripto, fija, lista, texto as cadena};

    #[test]
    fn escribe_y_lee_lo_mismo_que_python_y_typescript() {
        for v in lista(&cripto()["recovery"]) {
            let llave = fija(&v["key"]);
            assert_eq!(*texto(&llave), cadena(&v["text"]));
            assert_eq!(*qr(&llave), cadena(&v["qr"]));
            for entrada in lista(&v["accepted_inputs"]).iter().chain([&v["text"], &v["qr"]]) {
                assert_eq!(*leer(cadena(entrada)).unwrap(), llave);
                assert_eq!(*leer(&format!(" \n{}\t", cadena(entrada))).unwrap(), llave);
            }
            // Lite no manda el verificador a ningún servidor; aquí solo se comprueba la etiqueta.
            assert_eq!(hex(&*subllave(&llave, "monali:recovery:v1")), cadena(&v["verifier"]));
        }
    }

    #[test]
    fn cualquier_llave_da_la_vuelta() {
        for llave in [Zeroizing::new([0; LLAVE]), Zeroizing::new([255; LLAVE]), nueva()] {
            assert_eq!(leer(&texto(&llave)).unwrap(), llave);
        }
    }

    #[test]
    fn lo_que_no_es_una_llave_se_rechaza() {
        let bueno = texto(&[7; LLAVE]);
        let (corto, largo, raro) = (&bueno[1..], format!("{}A", *bueno), bueno.replace('A', "8"));
        for malo in ["", "monali-recovery:v1:", "ñ", corto, &largo, &raro] {
            assert_eq!(leer(malo).unwrap_err().codigo(), "formato");
        }
    }
}
