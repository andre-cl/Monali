/**
 * Firmas Ed25519 (fase 6c). Espejo de backend/apps/crypto/signing.py.
 * La llave de firma se deriva de la privada X25519: no se guarda en ningún lado.
 */
import sodium from "libsodium-wrappers-sumo";

export const SIGN = "monali:sign:v1";
const utf8 = (text: string) => new TextEncoder().encode(text);
const hex = (data: Uint8Array) => sodium.to_hex(data);

// Igual que keys.subkey (BLAKE2b con llave); aquí para no importar keys.ts (que importa este).
const subkey = (key: Uint8Array, label: string) =>
  sodium.crypto_generichash(32, utf8(label), key);

function keypair(privateKey: Uint8Array) {
  return sodium.crypto_sign_seed_keypair(subkey(privateKey, SIGN));
}

export const signPublic = (privateKey: Uint8Array) =>
  keypair(privateKey).publicKey;

export function sign(privateKey: Uint8Array, message: Uint8Array): Uint8Array {
  const pair = keypair(privateKey);
  try {
    return sodium.crypto_sign_detached(message, pair.privateKey);
  } finally {
    sodium.memzero(pair.privateKey);
  }
}

export function verify(
  signPublicKey: Uint8Array,
  message: Uint8Array,
  signature: Uint8Array,
): boolean {
  try {
    return sodium.crypto_sign_verify_detached(
      signature,
      message,
      signPublicKey,
    );
  } catch {
    return false; // llave o firma de largo equivocado
  }
}

const sha256hex = (data: Uint8Array) => hex(sodium.crypto_hash_sha256(data));

export const possessionMessage = (signPublicKey: Uint8Array) => {
  const prefix = utf8("monali:alta-firma:v1|");
  const out = new Uint8Array(prefix.length + signPublicKey.length);
  out.set(prefix);
  out.set(signPublicKey, prefix.length);
  return out;
};

/** La pública X25519 firmada con la de firma: así la huella también la cubre. */
export const publicKeyMessage = (publicKey: Uint8Array) => {
  const prefix = utf8("monali:publica:v1|");
  const out = new Uint8Array(prefix.length + publicKey.length);
  out.set(prefix);
  out.set(publicKey, prefix.length);
  return out;
};

export const grantMessage = (
  keyId: string,
  recipientId: number,
  envelope: Uint8Array,
) => utf8(`monali:entrega:v1|${keyId}|${recipientId}|${sha256hex(envelope)}`);

export const noteMessage = (
  recordUid: string,
  noteUid: string,
  rev: number,
  envelope: Uint8Array,
) =>
  utf8(`monali:nota:v1|${recordUid}|${noteUid}|${rev}|${sha256hex(envelope)}`);

/** Un adjunto firmado por quien lo sube: dónde va, y exactamente qué nombre y contenido. */
export const attachmentMessage = (
  recordUid: string,
  noteUid: string | null,
  addendumUid: string | null,
  attachmentUid: string,
  meta: Uint8Array,
  content: Uint8Array,
) =>
  utf8(
    `monali:adjunto:v1|${recordUid}|${noteUid ?? "-"}|${addendumUid ?? "-"}|${attachmentUid}|${sha256hex(meta)}|${sha256hex(content)}`,
  );

/** La nota y las firmas de sus adjuntos: quitar o cambiar uno rompe la de la nota. */
export function noteMessageV2(
  recordUid: string,
  noteUid: string,
  rev: number,
  envelope: Uint8Array,
  attachments: { uid: string; firma: Uint8Array | null }[],
) {
  // Mismo orden que Python (sorted de cadenas): por código de carácter, no por idioma.
  const listed = attachments
    .map((a) => `${a.uid}:${a.firma ? sha256hex(a.firma) : "-"}`)
    .sort();
  return utf8(
    `monali:nota:v2|${recordUid}|${noteUid}|${rev}|${sha256hex(envelope)}|${listed.join(",")}`,
  );
}

/** Huella para comparar en persona: 32 dígitos hex en 8 grupos. */
export function fingerprint(signPublicKey: Uint8Array): string {
  return hex(sodium.crypto_generichash(16, signPublicKey, null))
    .match(/.{4}/g)!
    .join(" ");
}

/** Campos del paquete de alta: la pública de firma, la prueba de que se tiene la privada y la
 * firma de la pública X25519. */
export function signBundle(privateKey: Uint8Array): {
  firma_publica: string;
  firma_prueba: string;
  publica_firma: string;
} {
  const pub = signPublic(privateKey);
  const b64 = (d: Uint8Array) =>
    sodium.to_base64(d, sodium.base64_variants.URLSAFE_NO_PADDING);
  return {
    firma_publica: b64(pub),
    firma_prueba: b64(sign(privateKey, possessionMessage(pub))),
    publica_firma: b64(
      sign(
        privateKey,
        publicKeyMessage(sodium.crypto_scalarmult_base(privateKey)),
      ),
    ),
  };
}
