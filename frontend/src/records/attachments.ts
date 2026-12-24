/** Subir, bajar y archivar adjuntos cifrados de un expediente. Los usan la pestaña Adjuntos, el editor
 * de notas (fase 9a) y las pruebas en papel (fase 8d). Lanzan FileTypeError o ApiError: cada pantalla
 * decide qué mensaje mostrar. */
import { ApiError, api, csrfToken } from "../api/client";
import { keyring } from "../crypto/keyring";
import { b64d, b64e } from "../crypto/keys";
import { attachmentMessage, sign, verify } from "../crypto/signing";
import { pinSigner } from "../crypto/trust";
import {
  decryptAttachment,
  decryptAttachmentMeta,
  encryptAttachment,
  noteParent,
  parentOf,
} from "./client";
import { FileTypeError, decodes, forDownload } from "./filetype";
import { keyOf } from "./useRecord";

/** De qué nota (o anexo de esa nota) es un adjunto; sin dueño, es suelto del expediente. */
export interface AttachmentOwner {
  nota: string;
  anexo?: string;
}

/** El archivo bajado no corresponde a la firma de quien lo subió: no se entrega. */
export class AttachmentSignatureError extends Error {}

/** Cifra con la llave vigente (y su nota en el contexto), firma y sube; devuelve el uid del adjunto. */
export async function uploadAttachment(
  latest: { keyId: string; key: Uint8Array },
  uid: string,
  file: File,
  owner?: AttachmentOwner,
  audio = false, // audio de la sesión (fase 13f): su propio límite, interruptor y consentimiento
): Promise<string> {
  const content = new Uint8Array(await file.arrayBuffer());
  const parent = owner ? noteParent(owner.nota, owner.anexo) : null;
  const parts = encryptAttachment(
    latest.key,
    latest.keyId,
    uid,
    file.name,
    content,
    parent,
    audio,
  );
  const me = keyring.current();
  if (!me) throw new Error("llavero cerrado"); // la pantalla no deja subir sin abrir las llaves
  const message = attachmentMessage(
    uid,
    owner?.nota ?? null,
    owner?.anexo ?? null,
    parts.uid,
    b64d(parts.meta),
    parts.archivo,
  );
  const form = new FormData();
  form.set("firma", b64e(sign(me.privateKey, message)));
  form.set("adjunto_uid", parts.uid);
  form.set("meta", parts.meta);
  form.set("archivo", new Blob([parts.archivo as BlobPart]), "cifrado.bin");
  if (owner) form.set("nota", owner.nota);
  if (owner?.anexo) form.set("anexo", owner.anexo);
  // multipart: fetch directo (api() manda JSON); misma cookie de sesión y CSRF.
  const query = audio ? "?audio=1" : "";
  const response = await fetch(`/api/expedientes/${uid}/adjuntos${query}`, {
    method: "POST",
    body: form,
    credentials: "same-origin",
    headers: { "X-CSRFToken": await csrfToken() },
  });
  if (!response.ok)
    throw new ApiError(
      response.status,
      await response.json().catch(() => ({})),
    );
  return parts.uid;
}

type Listed = {
  uid: string;
  meta: string;
  nota?: string | null;
  anexo?: string | null;
  autor?: number;
  firma?: string | null;
  autor_firma_publica?: string | null;
};

/** Nombre y tipo descifrados, o null si este navegador no tiene esa llave. */
export function attachmentMeta(
  keys: Map<string, Uint8Array>,
  uid: string,
  a: Listed,
) {
  const key = keyOf(keys, a.meta);
  return key
    ? decryptAttachmentMeta(key, uid, a.uid, a.meta, parentOf(a))
    : null;
}

/** Baja, revisa la firma, descifra y revisa el tipo; el archivo queda solo en memoria. null si este
 * navegador no tiene esa llave. La bajada queda en la bitácora del servidor (expedientes.adjunto_descarga). */
async function openAttachment(
  keys: Map<string, Uint8Array>,
  uid: string,
  a: Listed,
): Promise<{ blob: Blob; name: string } | null> {
  const key = keyOf(keys, a.meta);
  if (!key) return null;
  const meta = decryptAttachmentMeta(key, uid, a.uid, a.meta, parentOf(a));
  const response = await fetch(`/api/expedientes/${uid}/adjuntos/${a.uid}`, {
    credentials: "same-origin",
  });
  const content = new Uint8Array(await response.arrayBuffer());
  checkSignature(uid, a, content);
  const plain = decryptAttachment(key, uid, a.uid, content, parentOf(a));
  const file = forDownload(meta.nombre, plain);
  const blob = new Blob([plain as BlobPart], { type: file.type });
  // Con firma de audio pero sin audio dentro (lo pudo subir otro cliente): no se entrega (fase 13h).
  if (file.type.startsWith("audio/") && !(await decodes(blob)))
    throw new FileTypeError("tipo_no_permitido");
  return { blob, name: file.name };
}

/** Baja, descifra y entrega el archivo al navegador. `meta` es el sobre del nombre y tipo. */
export async function downloadAttachment(
  keys: Map<string, Uint8Array>,
  uid: string,
  a: Listed,
): Promise<void> {
  const file = await openAttachment(keys, uid, a);
  if (!file) return;
  const url = URL.createObjectURL(file.blob);
  Object.assign(document.createElement("a"), {
    href: url,
    download: file.name,
  }).click();
  URL.revokeObjectURL(url);
}

/** URL `blob:` del audio descifrado para un `<audio>` (fase 13g): vive en memoria y quien la pide
 * la revoca al salir. null si este navegador no tiene esa llave. */
export async function playAttachment(
  keys: Map<string, Uint8Array>,
  uid: string,
  a: Listed,
): Promise<string | null> {
  const file = await openAttachment(keys, uid, a);
  return file && URL.createObjectURL(file.blob);
}

/** Sin firma (versiones anteriores, datos sintéticos) no hay nada que revisar. */
function checkSignature(uid: string, a: Listed, content: Uint8Array): void {
  if (!a.firma || !a.autor_firma_publica || a.autor === undefined) return;
  try {
    pinSigner(a.autor, a.autor_firma_publica); // su llave de firma no cambió desde la primera vez
  } catch {
    throw new AttachmentSignatureError();
  }
  const message = attachmentMessage(
    uid,
    a.nota ?? null,
    a.anexo ?? null,
    a.uid,
    b64d(a.meta),
    content,
  );
  if (!verify(b64d(a.autor_firma_publica), message, b64d(a.firma)))
    throw new AttachmentSignatureError();
}

/** Archivar no borra (NOM-004): se sigue viendo y descargando. */
export const archiveAttachment = (uid: string, attachment: string) =>
  api(`/api/expedientes/${uid}/adjuntos/${attachment}/archivar`, {
    method: "POST",
  });
