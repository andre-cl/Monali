//! La identidad de quien usa Monali y lo que firma, igual que `backend/apps/crypto/signing.py` y
//! `frontend/src/crypto/signing.ts` (`spec/crypto-vectors.json`).
//!
//! La llave de firma no se guarda: su semilla se deriva de la privada X25519. Cada mensaje empieza
//! con su tipo y versión, para que una firma de un tipo nunca valga para otro.

use zeroize::Zeroizing;

use crate::llaves::{self, Uid, hex, subllave};
use crate::sodio::{self, FIRMA, Llave};

const SEMILLA: &str = "monali:sign:v1";

pub type Firma = [u8; FIRMA];

/// El par X25519 de la persona y su llave de firma. Sin `Debug`: lleva la privada.
pub struct Identidad {
    privada: Zeroizing<Llave>,
    semilla: Zeroizing<Llave>,
    pub publica: Llave,
    pub publica_firma: Llave,
}

impl Identidad {
    pub fn nueva() -> Self {
        Self::de_privada(llaves::nueva())
    }

    pub fn de_privada(privada: Zeroizing<Llave>) -> Self {
        let semilla = subllave(&privada, SEMILLA);
        let (publica, publica_firma) = (sodio::publica(&privada), sodio::publica_de_firma(&semilla));
        Self { privada, semilla, publica, publica_firma }
    }

    /// Solo para envolverla en un sobre.
    pub fn privada(&self) -> &Llave {
        &self.privada
    }

    /// Prueba de que quien da de alta su pública de firma tiene la privada.
    pub fn firmar_posesion(&self) -> Firma {
        self.firmar(&[b"monali:alta-firma:v1|", &self.publica_firma[..]].concat())
    }

    /// Siempre v2: la firma cubre también los adjuntos de la nota.
    pub fn firmar_nota(&self, nota: &NotaFirmada<'_>) -> Firma {
        self.firmar(nota.v2().as_bytes())
    }

    pub fn firmar_adjunto(&self, adjunto: &AdjuntoFirmado<'_>) -> Firma {
        self.firmar(adjunto.mensaje().as_bytes())
    }

    fn firmar(&self, mensaje: &[u8]) -> Firma {
        sodio::firmar(&self.semilla, mensaje)
    }
}

/// Para comparar en persona: 32 dígitos hexadecimales en 8 grupos.
pub fn huella(publica_firma: &Llave) -> String {
    let resumen: [u8; 16] = sodio::blake2b(publica_firma, &[]);
    resumen.chunks(2).map(hex).collect::<Vec<_>>().join(" ")
}

/// Lo que cubre la firma de una nota.
pub struct NotaFirmada<'a> {
    pub expediente: &'a Uid,
    pub nota: &'a Uid,
    pub rev: u32,
    pub sobre: &'a [u8],
    /// Los de la nota, no los de sus anexos. Sin firma solo hay datos sintéticos o de antes.
    pub adjuntos: &'a [(&'a Uid, Option<&'a Firma>)],
}

impl NotaFirmada<'_> {
    fn mensaje(&self, version: u8) -> String {
        let Self { expediente, nota, rev, sobre, .. } = self;
        format!("monali:nota:v{version}|{expediente}|{nota}|{rev}|{}", hex(&sodio::sha256(sobre)))
    }

    fn v2(&self) -> String {
        let firma = |f: Option<&Firma>| f.map_or_else(|| "-".to_owned(), |f| hex(&sodio::sha256(f)));
        let mut adjuntos: Vec<_> =
            self.adjuntos.iter().map(|(uid, f)| format!("{uid}:{}", firma(*f))).collect();
        adjuntos.sort_unstable();
        format!("{}|{}", self.mensaje(2), adjuntos.join(","))
    }

    /// La v1 no cubre adjuntos: solo vale si la nota no tiene. Si no, quitarle los adjuntos a una
    /// v2 se podría disfrazar de v1.
    pub fn verifica(&self, publica_firma: &Llave, firma: &Firma) -> bool {
        sodio::verificar(publica_firma, self.v2().as_bytes(), firma)
            || self.adjuntos.is_empty() && sodio::verificar(publica_firma, self.mensaje(1).as_bytes(), firma)
    }
}

/// Lo que cubre la firma de un adjunto: dónde va y exactamente qué nombre y contenido.
pub struct AdjuntoFirmado<'a> {
    pub expediente: &'a Uid,
    pub nota: Option<&'a Uid>,
    pub anexo: Option<&'a Uid>,
    pub adjunto: &'a Uid,
    /// Los dos sobres, tal como se guardan.
    pub meta: &'a [u8],
    pub contenido: &'a [u8],
}

impl AdjuntoFirmado<'_> {
    fn mensaje(&self) -> String {
        let uid = |u: Option<&Uid>| u.map_or_else(|| "-".to_owned(), Uid::to_string);
        format!(
            "monali:adjunto:v1|{}|{}|{}|{}|{}|{}",
            self.expediente,
            uid(self.nota),
            uid(self.anexo),
            self.adjunto,
            hex(&sodio::sha256(self.meta)),
            hex(&sodio::sha256(self.contenido)),
        )
    }

    pub fn verifica(&self, publica_firma: &Llave, firma: &Firma) -> bool {
        sodio::verificar(publica_firma, self.mensaje().as_bytes(), firma)
    }
}

#[cfg(test)]
mod tests {
    use serde_json::Value;

    use super::*;
    use crate::pruebas::{b64, cripto, fija, hex as de_hex, lista, texto};

    fn uid(v: &Value) -> Uid {
        Uid::leer(texto(v)).unwrap()
    }

    #[test]
    fn deriva_y_firma_lo_mismo_que_python_y_typescript() {
        for v in lista(&cripto()["signing"]) {
            let yo = Identidad::de_privada(Zeroizing::new(fija(&v["private_key"])));
            assert_eq!(*yo.privada(), fija(&v["private_key"]));
            assert_eq!(yo.publica_firma, fija(&v["sign_public"]));
            assert_eq!(huella(&yo.publica_firma), texto(&v["fingerprint"]));
            assert_eq!(yo.firmar_posesion(), fija(&v["possession_signature"]));

            // Lite no da de alta públicas ni entrega llaves en un servidor: aquí solo se comprueba que
            // la llave de firma es la misma.
            let publica = [b"monali:publica:v1|", &yo.publica[..]].concat();
            assert_eq!(yo.firmar(&publica), fija(&v["public_key_signature"]));
            let g = &v["grant"];
            let resumen = hex(&sodio::sha256(&b64(&g["envelope"])));
            let entrega = format!("monali:entrega:v1|{}|{}|{resumen}", texto(&g["key_id"]), g["recipient"]);
            assert_eq!(entrega.as_bytes(), de_hex(&g["message"]));
            assert_eq!(yo.firmar(entrega.as_bytes()), fija(&g["signature"]));
        }
    }

    #[test]
    fn la_nota_se_lee_en_v1_y_v2_y_se_escribe_en_v2() {
        for v in lista(&cripto()["signing"]) {
            let yo = Identidad::de_privada(Zeroizing::new(fija(&v["private_key"])));
            let (n, v2) = (&v["note"], &v["note_v2"]);
            let (expediente, nota, sobre) = (uid(&n["record_uid"]), uid(&n["note_uid"]), b64(&n["envelope"]));
            let adjuntos: Vec<(Uid, Option<Firma>)> = lista(&v2["attachments"])
                .iter()
                .map(|a| (uid(&a[0]), a[1].is_string().then(|| fija(&a[1]))))
                .collect();
            let adjuntos: Vec<_> = adjuntos.iter().map(|(u, f)| (u, f.as_ref())).collect();
            let rev = n["rev"].as_u64().unwrap() as u32;
            let con =
                |adjuntos| NotaFirmada { expediente: &expediente, nota: &nota, rev, sobre: &sobre, adjuntos };
            let (sola, completa) = (con(&[]), con(&adjuntos));

            assert_eq!(sola.mensaje(1).as_bytes(), de_hex(&n["message"]));
            assert_eq!(completa.v2().as_bytes(), de_hex(&v2["message"]));
            assert_eq!(yo.firmar_nota(&completa), fija(&v2["signature"]));

            let (firma_v1, firma_v2) = (fija(&n["signature"]), fija(&v2["signature"]));
            assert!(sola.verifica(&yo.publica_firma, &firma_v1));
            assert!(completa.verifica(&yo.publica_firma, &firma_v2));
            assert!(!completa.verifica(&yo.publica_firma, &firma_v1), "la v1 no cubre adjuntos");
            assert!(!sola.verifica(&yo.publica_firma, &firma_v2), "le quitaron los adjuntos");
            assert!(!NotaFirmada { rev: rev + 1, ..con(&[]) }.verifica(&yo.publica_firma, &firma_v1));
            assert!(!sola.verifica(&Identidad::nueva().publica_firma, &firma_v1));

            let al_reves: Vec<_> = adjuntos.iter().rev().copied().collect();
            assert!(con(&al_reves).verifica(&yo.publica_firma, &firma_v2), "el orden no importa");
        }
    }

    #[test]
    fn el_adjunto_se_firma_con_su_lugar_y_sus_dos_sobres() {
        for v in lista(&cripto()["signing"]) {
            let yo = Identidad::de_privada(Zeroizing::new(fija(&v["private_key"])));
            let a = &v["attachment"];
            let (expediente, nota, adjunto) =
                (uid(&a["record_uid"]), uid(&a["note_uid"]), uid(&a["attachment_uid"]));
            let (meta, contenido) = (b64(&a["meta"]), b64(&a["content"]));
            let con = |nota, anexo| AdjuntoFirmado {
                expediente: &expediente,
                nota,
                anexo,
                adjunto: &adjunto,
                meta: &meta,
                contenido: &contenido,
            };
            let bueno = con(Some(&nota), None);
            assert_eq!(bueno.mensaje().as_bytes(), de_hex(&a["message"]));
            let firma = yo.firmar_adjunto(&bueno);
            assert_eq!(firma, fija(&a["signature"]));
            assert!(bueno.verifica(&yo.publica_firma, &firma));
            assert!(!con(None, None).verifica(&yo.publica_firma, &firma));
            assert!(!con(Some(&nota), Some(&nota)).verifica(&yo.publica_firma, &firma));
        }
    }
}
