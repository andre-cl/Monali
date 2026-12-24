/**
 * Lo que hace el NAVEGADOR con un expediente: cifrar y descifrar secciones, notas,
 * anexos, tareas y adjuntos, validar notas contra su plantilla y firmar.
 * Espejo de backend/apps/records/client.py; spec/record-client-vectors.json prueba que coinciden.
 */
import sodium from "libsodium-wrappers-sumo";

import {
  CryptoError,
  decrypt,
  encrypt,
  keyId as envelopeKeyId,
  openSealed,
  seal,
} from "../crypto/envelope";
import { b64d, b64e, subkey } from "../crypto/keys";
import {
  grantMessage,
  noteMessage,
  noteMessageV2,
  sign,
  verify,
} from "../crypto/signing";
import {
  pinSigner,
  verifyGrant,
  type SignedGrant,
  type TrustContext,
} from "../crypto/trust";
import { HEAD_BYTES, check as checkFileType } from "./filetype";
import type { Answers } from "../assessments/score";

const utf8 = new TextEncoder();
const text = new TextDecoder();

export const recordKeyId = (recordUid: string, version: number) =>
  `rec:${recordUid.replace(/-/g, "")}:${version}`;
export const recordContext = (keyId: string) => `record-key:${keyId}`;
export const sectionContext = (r: string, section: string, version: number) =>
  `record:${r}:${section}:${version}`;
export const noteContext = (r: string, note: string, rev: number) =>
  `record:${r}:nota:${note}:${rev}`;
export const addendumContext = (r: string, note: string, addendum: string) =>
  `record:${r}:nota:${note}:anexo:${addendum}`;
export const taskContext = (r: string, task: string, rev: number) =>
  `record:${r}:tarea:${task}:${rev}`;
export const resultContext = (r: string, result: string) =>
  `record:${r}:prueba:${result}`;
/** Padre de un adjunto de nota o de uno de sus anexos: entra en su contexto (fase 9a). */
export const noteParent = (note: string, addendum?: string | null) =>
  `nota:${note}` + (addendum ? `:anexo:${addendum}` : "");
/** El padre de un adjunto tal como lo lista el servidor (null = suelto, del expediente). */
export const parentOf = (a: { nota?: string | null; anexo?: string | null }) =>
  a.nota ? noteParent(a.nota, a.anexo) : null;
// Sin padre, el contexto de siempre: los adjuntos sueltos de antes siguen abriendo.
export const attachmentContext = (
  r: string,
  a: string,
  part: "contenido" | "meta",
  parent?: string | null,
) => `record:${r}:${parent ? `${parent}:` : ""}adjunto:${a}:${part}`;

const sealJson = (
  key: Uint8Array,
  keyId: string,
  data: unknown,
  context: string,
) => b64e(encrypt(key, keyId, utf8.encode(JSON.stringify(data)), context));
const openJson = <T>(key: Uint8Array, sobre: string, context: string): T =>
  JSON.parse(text.decode(decrypt(key, b64d(sobre), context))) as T;

/** Cuerpo para crear un expediente (o subir la versión siguiente de su llave), con entregas firmadas. */
export function newRecord(
  recordKey: Uint8Array,
  recipients: Record<number, Uint8Array>,
  opts: {
    signerPrivate: Uint8Array;
    recordUid?: string;
    version?: number;
    orgKey?: { keyId: string; key: Uint8Array } | null;
  },
) {
  const recordUid = opts.recordUid ?? crypto.randomUUID();
  const keyId = recordKeyId(recordUid, opts.version ?? 1);
  const entregas: Record<string, string> = {};
  const firmas: Record<string, string> = {};
  for (const [user, publicKey] of Object.entries(recipients)) {
    const sealed = seal(publicKey, keyId, recordKey);
    entregas[user] = b64e(sealed);
    firmas[user] = b64e(
      sign(opts.signerPrivate, grantMessage(keyId, Number(user), sealed)),
    );
  }
  const copia = opts.orgKey
    ? b64e(
        encrypt(
          opts.orgKey.key,
          opts.orgKey.keyId,
          recordKey,
          recordContext(keyId),
        ),
      )
    : null;
  return { record_uid: recordUid, copia_org: copia, entregas, firmas };
}

/** Una entrega firmada para otra persona (compartir, reasignar). */
export function grantFor(
  recordKey: Uint8Array,
  keyId: string,
  userId: number,
  publicKey: Uint8Array,
  signerPrivate: Uint8Array,
) {
  const sealed = seal(publicKey, keyId, recordKey);
  return {
    usuario: userId,
    sobre: b64e(sealed),
    firma: b64e(sign(signerPrivate, grantMessage(keyId, userId, sealed))),
  };
}

/** Abre mis entregas de un expediente, verificando cada firma antes. */
export function openRecordKeys(
  grants: SignedGrant[],
  me: { publicKey: Uint8Array; privateKey: Uint8Array },
  trust: TrustContext,
): Map<string, Uint8Array> {
  const out = new Map<string, Uint8Array>();
  for (const grant of grants) {
    verifyGrant(grant, trust);
    out.set(
      grant.key_id,
      openSealed(me.publicKey, me.privateKey, b64d(grant.sobre)),
    );
  }
  return out;
}

export const encryptSection = (
  key: Uint8Array,
  keyId: string,
  r: string,
  section: string,
  version: number,
  data: unknown,
) => ({
  version,
  sobre: sealJson(key, keyId, data, sectionContext(r, section, version)),
});
export const decryptSection = <T = unknown>(
  key: Uint8Array,
  r: string,
  section: string,
  version: number,
  sobre: string,
) => openJson<T>(key, sobre, sectionContext(r, section, version));

// --- Notas ---

export interface TemplateField {
  id: string;
  tipo:
    | "texto_enriquecido"
    | "texto_corto"
    | "escala"
    | "si_no"
    | "seleccion"
    | "fecha"
    | "numero";
  etiqueta: string | Record<string, string>;
  ayuda?: string | Record<string, string>;
  obligatorio?: boolean;
  opciones?: { valor: string; etiqueta: string | Record<string, string> }[];
  min?: number;
  max?: number;
  alerta?: { igual?: unknown; al_menos?: number; a_lo_mas?: number };
}
export interface TemplateDefinition {
  clave: string;
  nombre: string | Record<string, string>;
  campos: TemplateField[];
}
export type NoteValues = Record<string, unknown>;
export interface NoteContent {
  campos: NoteValues;
  alertas: string[];
  // Fase 13e: la transcripción de la sesión (capa B, aquí dentro) y la marca de que la nota la
  // empezó la IA («Generado por IA, verifica»). La firma de la nota cubre las dos.
  transcripcion?: string;
  ia?: boolean;
}
export type NoteExtra = Pick<NoteContent, "transcripcion" | "ia">;

export class NoteError extends Error {
  readonly field: string;
  constructor(field: string) {
    super(field);
    this.name = "NoteError";
    this.field = field;
  }
}

export const empty = (v: unknown) =>
  v === null || v === undefined || (typeof v === "string" && !v.trim());
const isNumber = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);

function validValue(field: TemplateField, v: unknown): boolean {
  switch (field.tipo) {
    case "texto_enriquecido":
    case "texto_corto":
      return typeof v === "string";
    case "si_no":
      return typeof v === "boolean";
    case "seleccion":
      return (field.opciones ?? []).some((o) => o.valor === v);
    case "escala":
      return (
        isNumber(v) &&
        Number.isInteger(v) &&
        v >= (field.min ?? 0) &&
        v <= (field.max ?? 0)
      );
    case "numero":
      return isNumber(v);
    case "fecha":
      return (
        typeof v === "string" &&
        /^\d{4}-\d{2}-\d{2}$/.test(v) &&
        !Number.isNaN(Date.parse(v))
      );
  }
}

/** Los obligatorios vacíos, todos y en orden: para decir de una vez qué falta antes de firmar. */
export const missingFields = (
  definition: TemplateDefinition,
  values: NoteValues,
) =>
  definition.campos
    .filter((f) => f.obligatorio && empty(values[f.id]))
    .map((f) => f.id);

export function alerted(field: TemplateField, v: unknown): boolean {
  const rule = field.alerta ?? {};
  if ("igual" in rule) return v === rule.igual;
  return (
    (rule.al_menos !== undefined && (v as number) >= rule.al_menos) ||
    (rule.a_lo_mas !== undefined && (v as number) <= rule.a_lo_mas)
  );
}

/** Valida contra la versión de la plantilla y devuelve los ids con alerta. `complete=false` en borradores. */
export function checkNote(
  definition: TemplateDefinition,
  values: NoteValues,
  complete: boolean,
): string[] {
  const fields = new Map(definition.campos.map((f) => [f.id, f]));
  const unknown = Object.keys(values)
    .filter((k) => !fields.has(k))
    .sort();
  if (unknown.length) throw new NoteError(unknown[0]);
  const alerts: string[] = [];
  for (const field of definition.campos) {
    const v = values[field.id];
    if (empty(v)) {
      if (complete && field.obligatorio) throw new NoteError(field.id);
      continue;
    }
    if (!validValue(field, v)) throw new NoteError(field.id);
    if (field.alerta && alerted(field, v)) alerts.push(field.id);
  }
  return alerts;
}

export function encryptNote(
  key: Uint8Array,
  keyId: string,
  r: string,
  note: string,
  rev: number,
  definition: TemplateDefinition,
  values: NoteValues,
  opts: { templateId: number; templateVersion: number; complete: boolean },
  extra: NoteExtra = {},
) {
  const alertas = checkNote(definition, values, opts.complete);
  return {
    rev,
    sobre: sealJson(
      key,
      keyId,
      { ...extra, campos: values, alertas } satisfies NoteContent,
      noteContext(r, note, rev),
    ),
    plantilla: opts.templateId,
    version_plantilla: opts.templateVersion,
    con_alerta: alertas.length > 0,
  };
}

export const decryptNote = (
  key: Uint8Array,
  r: string,
  note: string,
  rev: number,
  sobre: string,
) => openJson<NoteContent>(key, sobre, noteContext(r, note, rev));

/** Firma del autor sobre la revisión exacta que tiene a la vista y las firmas de sus adjuntos. */
export const signNote = (
  privateKey: Uint8Array,
  r: string,
  note: string,
  rev: number,
  sobre: string,
  adjuntos: AttachmentOut[],
) =>
  b64e(
    sign(
      privateKey,
      noteMessageV2(r, note, rev, b64d(sobre), signedAttachments(adjuntos)),
    ),
  );

const signedAttachments = (adjuntos: AttachmentOut[]) =>
  adjuntos.map((a) => ({ uid: a.uid, firma: a.firma ? b64d(a.firma) : null }));

export function encryptAddendum(
  key: Uint8Array,
  keyId: string,
  r: string,
  note: string,
  body: string,
) {
  const uid = crypto.randomUUID();
  return {
    uid,
    sobre: b64e(
      encrypt(key, keyId, utf8.encode(body), addendumContext(r, note, uid)),
    ),
  };
}
export const decryptAddendum = (
  key: Uint8Array,
  r: string,
  note: string,
  addendum: string,
  sobre: string,
) => text.decode(decrypt(key, b64d(sobre), addendumContext(r, note, addendum)));

export const encryptTask = (
  key: Uint8Array,
  keyId: string,
  r: string,
  task: string,
  rev: number,
  body: string,
) => ({
  rev,
  sobre: b64e(
    encrypt(key, keyId, utf8.encode(body), taskContext(r, task, rev)),
  ),
});
export const decryptTask = (
  key: Uint8Array,
  r: string,
  task: string,
  rev: number,
  sobre: string,
) => text.decode(decrypt(key, b64d(sobre), taskContext(r, task, rev)));

/** Lo que calificó el navegador (fase 8b). Al servidor solo le llega `con_alerta`. */
export interface ResultContent {
  respuestas: Answers;
  puntajes: Record<string, { puntaje: number; corte: number | null }>;
  alertas: string[];
}

export const encryptResult = (
  key: Uint8Array,
  keyId: string,
  r: string,
  result: string,
  data: ResultContent,
  opts: { testId: number; testVersion: number },
) => ({
  sobre: sealJson(key, keyId, data, resultContext(r, result)),
  prueba: opts.testId,
  version_prueba: opts.testVersion,
  con_alerta: data.alertas.length > 0,
});
export const decryptResult = (
  key: Uint8Array,
  r: string,
  result: string,
  sobre: string,
) => openJson<ResultContent>(key, sobre, resultContext(r, result));

// Consentimientos (fase 9b): el texto que vio el paciente va cifrado; su SHA-256, en claro.
export const consentContext = (r: string, consent: string) =>
  `record:${r}:consentimiento:${consent}`;
/** El texto que ve el paciente: las variables {{x}} de la plantilla con su valor (o vacío). */
export const fillConsent = (template: string, values: Record<string, string>) =>
  template.replace(/{{\s*(\w+)\s*}}/g, (_m, name: string) => values[name] ?? "");
export const consentHash = (texto: string) =>
  sodium.to_hex(sodium.crypto_hash_sha256(utf8.encode(texto)));

/** En sesión: {texto, nombre, trazo (PNG en data URL o null)}. En papel: {nombre}. */
export interface ConsentContent {
  texto?: string;
  nombre: string;
  trazo?: string | null;
}
export const encryptConsent = (
  key: Uint8Array,
  keyId: string,
  r: string,
  consent: string,
  data: ConsentContent,
) => ({ sobre: sealJson(key, keyId, data, consentContext(r, consent)) });
export const decryptConsent = (
  key: Uint8Array,
  r: string,
  consent: string,
  sobre: string,
) => openJson<ConsentContent>(key, sobre, consentContext(r, consent));

// Resultados remotos (fase 8c): el paciente sella a la pública del link, derivada de la
// llave del expediente; el contexto va DENTRO (la sealed box no admite AAD) y se compara al abrir.
const hex = (uid: string) => uid.replace(/-/g, "");
export const remoteKeyId = (recordKeyId: string, link: string) =>
  `${recordKeyId}:remota:${hex(link)}`;
/** La llave del expediente que abre un resultado (el key_id remoto la lleva como prefijo). */
export const resultRecordKeyId = (sobre: string) =>
  envelopeKeyId(b64d(sobre)).split(":remota:")[0];

export function remoteKeypair(recordKey: Uint8Array, link: string) {
  const privateKey = subkey(recordKey, `monali:prueba-remota:v1:${hex(link)}`);
  return { publicKey: sodium.crypto_scalarmult_base(privateKey), privateKey };
}

/** Lo hace el navegador del paciente. Al servidor solo le llega `con_alerta`. */
export function sealRemoteResult(
  publicKey: Uint8Array,
  keyId: string,
  r: string,
  result: string,
  data: ResultContent,
) {
  const content = { contexto: resultContext(r, result), ...data };
  return {
    uid: result,
    sobre: b64e(seal(publicKey, keyId, utf8.encode(JSON.stringify(content)))),
    con_alerta: data.alertas.length > 0,
  };
}

export const openRemoteResult = (
  recordKey: Uint8Array,
  r: string,
  result: string,
  sobre: string,
) => openRemote<ResultContent>(recordKey, resultContext(r, result), sobre);

function openRemote<T>(recordKey: Uint8Array, context: string, sobre: string): T {
  const data = b64d(sobre);
  const { publicKey, privateKey } = remoteKeypair(
    recordKey,
    envelopeKeyId(data).split(":remota:")[1] ?? "",
  );
  const { contexto, ...content } = JSON.parse(
    text.decode(openSealed(publicKey, privateKey, data)),
  ) as T & { contexto: string };
  if (contexto !== context) throw new CryptoError("autenticacion"); // lo movieron a otro resultado o consentimiento
  return content as T;
}

// Consentimiento por link (fase 9c): el mismo par por link, con el contexto del consentimiento.
/** Lo hace el navegador del paciente: {texto, nombre, trazo} sellado y el SHA-256 del texto en claro. */
export function sealRemoteConsent(
  publicKey: Uint8Array,
  keyId: string,
  r: string,
  consent: string,
  data: ConsentContent & { texto: string },
) {
  const content = { contexto: consentContext(r, consent), ...data };
  return {
    uid: consent,
    sobre: b64e(seal(publicKey, keyId, utf8.encode(JSON.stringify(content)))),
    texto_sha256: consentHash(data.texto),
  };
}

export const openRemoteConsent = (
  recordKey: Uint8Array,
  r: string,
  consent: string,
  sobre: string,
) => openRemote<ConsentContent>(recordKey, consentContext(r, consent), sobre);

// --- Adjuntos ---

/** Revisa el tipo por contenido ANTES de cifrar (después el servidor ya no puede verlo). */
export function encryptAttachment(
  key: Uint8Array,
  keyId: string,
  r: string,
  filename: string,
  content: Uint8Array,
  parent?: string | null,
  audio = false, // el de la sesión (fase 13f): solo admite audio
) {
  const mime = checkFileType(filename, content.slice(0, HEAD_BYTES), audio);
  const uid = crypto.randomUUID();
  return {
    uid,
    archivo: encrypt(
      key,
      keyId,
      content,
      attachmentContext(r, uid, "contenido", parent),
    ),
    meta: sealJson(
      key,
      keyId,
      { nombre: filename, tipo: mime },
      attachmentContext(r, uid, "meta", parent),
    ),
  };
}
export const decryptAttachmentMeta = (
  key: Uint8Array,
  r: string,
  uid: string,
  meta: string,
  parent?: string | null,
) =>
  openJson<{ nombre: string; tipo: string }>(
    key,
    meta,
    attachmentContext(r, uid, "meta", parent),
  );
export const decryptAttachment = (
  key: Uint8Array,
  r: string,
  uid: string,
  data: Uint8Array,
  parent?: string | null,
) => decrypt(key, data, attachmentContext(r, uid, "contenido", parent));

// --- Firma de notas ---

/** Un adjunto como lo lista el servidor. `nota`/`anexo` entran en su contexto; ver parentOf. */
export interface AttachmentOut {
  uid: string;
  meta: string;
  tamano: number;
  fecha: string;
  nota: string | null;
  anexo: string | null;
  archivado: string | null;
  /** Firma Ed25519 de quien lo subió; nula en los anteriores y en datos sintéticos. */
  autor: number;
  firma: string | null;
  autor_firma_publica: string | null;
}

export interface NoteOut {
  uid: string;
  autor: number;
  autor_nombre: string;
  autor_cedula: string;
  plantilla: number;
  version_plantilla: number;
  rev: number;
  sobre: string;
  con_alerta: boolean;
  firmada: boolean;
  fecha_firma: string | null;
  sha256: string | null;
  firma_autor: string | null;
  autor_firma_publica: string | null;
  creada: string;
  actualizada: string;
  anexos: {
    uid: string;
    autor: number;
    sobre: string;
    fecha: string;
    adjuntos: AttachmentOut[];
  }[];
  adjuntos: AttachmentOut[];
}

/** 'ok' si la firma del autor verifica; 'sin' en datos sintéticos; 'mala' si no cuadra o su llave cambió. */
export function noteSignatureStatus(
  note: NoteOut,
  recordUid: string,
): "ok" | "sin" | "mala" {
  if (!note.firma_autor || !note.autor_firma_publica) return "sin";
  try {
    pinSigner(note.autor, note.autor_firma_publica);
  } catch {
    return "mala";
  }
  const [pub, firma, sobre] = [
    b64d(note.autor_firma_publica),
    b64d(note.firma_autor),
    b64d(note.sobre),
  ];
  const v2 = noteMessageV2(
    recordUid,
    note.uid,
    note.rev,
    sobre,
    signedAttachments(note.adjuntos),
  );
  if (verify(pub, v2, firma)) return "ok";
  // v1 no cubre adjuntos: solo vale si la nota no tiene. Si no, quitar los
  // adjuntos de una v2 se podría disfrazar de v1.
  const v1ok =
    note.adjuntos.length === 0 &&
    verify(pub, noteMessage(recordUid, note.uid, note.rev, sobre), firma);
  return v1ok ? "ok" : "mala";
}
