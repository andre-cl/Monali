// @vitest-environment node
/** Los vectores de spec/crypto-vectors.json, del lado del navegador. pytest corre los mismos. */
import sodium from "libsodium-wrappers-sumo";
import { beforeAll, describe, expect, it } from "vitest";

import vectors from "../../../spec/crypto-vectors.json";
import {
  CryptoError,
  decrypt,
  encrypt,
  keyId,
  openSealed,
  ready,
  seal,
} from "./envelope";
import {
  PRIVATE_KEY_CONTEXT,
  WRAP,
  accessKey,
  b64d,
  b64e,
  buildUserBundle,
  decodeRecovery,
  deriveMaster,
  encodeRecovery,
  newKeypair,
  recoveryQr,
  recoveryVerifier,
  subkey,
} from "./keys";
import {
  attachmentMessage,
  fingerprint,
  grantMessage,
  noteMessage,
  noteMessageV2,
  possessionMessage,
  publicKeyMessage,
  sign,
  signPublic,
  verify,
} from "./signing";

const hex = (text: string) => sodium.from_hex(text);
const toHex = (data: Uint8Array) => sodium.to_hex(data);

beforeAll(async () => {
  await ready;
});

describe("vectores compartidos con Python", () => {
  it.each(vectors.kdf)("KDF ops=$ops mem=$mem", (v) => {
    const master = deriveMaster(v.password, hex(v.salt), v.ops, v.mem);
    expect(toHex(master)).toBe(v.master);
    expect(accessKey(master)).toBe(v.access_key);
    expect(toHex(subkey(master, WRAP))).toBe(v.wrap_key);
  });

  it.each(vectors.aead)(
    "cifra igual que Python y descifra lo de Python: $key_id",
    (v) => {
      const plaintext = hex(v.plaintext);
      const produced = encrypt(
        hex(v.key),
        v.key_id,
        plaintext,
        v.context,
        hex(v.nonce),
      );
      expect(b64e(produced)).toBe(v.envelope);
      expect(toHex(decrypt(hex(v.key), b64d(v.envelope), v.context))).toBe(
        v.plaintext,
      );
    },
  );

  it.each(vectors.sealed)("abre la sealed box de Python", (v) => {
    const data = b64d(v.envelope);
    expect(keyId(data)).toBe(v.key_id);
    expect(toHex(openSealed(hex(v.public_key), hex(v.secret_key), data))).toBe(
      v.plaintext,
    );
  });

  it("codifica la llave de recuperación igual", () => {
    for (const v of vectors.recovery) {
      const key = hex(v.key);
      expect(encodeRecovery(key)).toBe(v.text);
      expect(recoveryQr(key)).toBe(v.qr);
      expect(recoveryVerifier(key)).toBe(v.verifier);
      for (const text of [v.text, v.qr, ...v.accepted_inputs])
        expect(toHex(decodeRecovery(text))).toBe(v.key);
    }
  });

  it.each(vectors.errors)("error $code", (v) => {
    const data = b64d(v.envelope);
    const run = () =>
      v.op === "decrypt"
        ? decrypt(hex(v.key!), data, v.context)
        : openSealed(hex(v.public_key!), hex(v.secret_key!), data);
    expect(run).toThrow(CryptoError);
    try {
      run();
    } catch (error) {
      expect((error as CryptoError).code).toBe(v.code);
    }
  });
});

describe("propiedades", () => {
  it("sealed box de ida y vuelta, y otro destinatario no la abre", () => {
    const me = newKeypair();
    const other = newKeypair();
    const sealed = seal(me.publicKey, "org:1", hex("00ff"));
    expect(toHex(openSealed(me.publicKey, me.privateKey, sealed))).toBe("00ff");
    expect(() => openSealed(other.publicKey, other.privateKey, sealed)).toThrow(
      CryptoError,
    );
  });

  it("el paquete de alta se abre con la contraseña y con la llave de recuperación", () => {
    const { bundle, recoveryText } = buildUserBundle(
      "una-clave-larga-123",
      1,
      8192,
    );
    const master = deriveMaster(
      "una-clave-larga-123",
      b64d(bundle.kdf.salt),
      1,
      8192,
    );
    expect(bundle.acceso).toBe(accessKey(master));
    const byPassword = decrypt(
      subkey(master, WRAP),
      b64d(bundle.privada),
      PRIVATE_KEY_CONTEXT,
    );
    const byRecovery = decrypt(
      decodeRecovery(recoveryText),
      b64d(bundle.recuperacion),
      PRIVATE_KEY_CONTEXT,
    );
    expect(toHex(byPassword)).toBe(toHex(byRecovery));
  });

  it("un código mal escrito no es una llave", () => {
    expect(() => decodeRecovery("ABCD")).toThrow(CryptoError);
    expect(() => decodeRecovery("!!!!")).toThrow(CryptoError);
    expect(() => b64d("***")).toThrow(CryptoError);
    expect(() => encrypt(new Uint8Array(3), "k", new Uint8Array())).toThrow(
      RangeError,
    );
    expect(() => encrypt(new Uint8Array(32), "ñ", new Uint8Array())).toThrow(
      RangeError,
    );
  });
});

describe("firmas Ed25519 (mismos vectores que Python)", () => {
  it.each(vectors.signing)("firma derivada, entrega y nota", (v) => {
    const privateKey = hex(v.private_key);
    const pub = signPublic(privateKey);
    expect(toHex(pub)).toBe(v.sign_public);
    expect(fingerprint(pub)).toBe(v.fingerprint);
    expect(toHex(sign(privateKey, possessionMessage(pub)))).toBe(
      v.possession_signature,
    );
    const x25519 = sodium.crypto_scalarmult_base(privateKey);
    expect(toHex(sign(privateKey, publicKeyMessage(x25519)))).toBe(
      v.public_key_signature,
    );
    const grant = grantMessage(
      v.grant.key_id,
      v.grant.recipient,
      b64d(v.grant.envelope),
    );
    expect(toHex(grant)).toBe(v.grant.message);
    expect(toHex(sign(privateKey, grant))).toBe(v.grant.signature);
    const note = noteMessage(
      v.note.record_uid,
      v.note.note_uid,
      v.note.rev,
      b64d(v.note.envelope),
    );
    expect(toHex(note)).toBe(v.note.message);
    expect(verify(pub, note, hex(v.note.signature))).toBe(true);
    expect(verify(pub, grant, hex(v.note.signature))).toBe(false);
    const a = v.attachment;
    const attachment = attachmentMessage(
      a.record_uid,
      a.note_uid,
      null,
      a.attachment_uid,
      b64d(a.meta),
      b64d(a.content),
    );
    expect(toHex(attachment)).toBe(a.message);
    expect(toHex(sign(privateKey, attachment))).toBe(a.signature);
    const listed = v.note_v2.attachments.map(([uid, sig]) => ({
      uid: uid!,
      firma: sig ? hex(sig) : null,
    }));
    const v2 = noteMessageV2(
      v.note.record_uid,
      v.note.note_uid,
      v.note.rev,
      b64d(v.note.envelope),
      listed,
    );
    expect(toHex(v2)).toBe(v.note_v2.message);
    expect(verify(pub, v2, hex(v.note_v2.signature))).toBe(true);
  });
});
