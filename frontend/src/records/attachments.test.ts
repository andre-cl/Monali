// @vitest-environment node
// Firma de adjuntos y su vínculo con la firma de la nota.
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { ready } from "../crypto/envelope";
import { b64d, b64e, newKeypair } from "../crypto/keys";
import {
  attachmentMessage,
  noteMessage,
  sign,
  signPublic,
} from "../crypto/signing";
import {
  AttachmentSignatureError,
  downloadAttachment,
  playAttachment,
} from "./attachments";
import { FileTypeError } from "./filetype";
import { stubDecoder } from "./stubDecoder";
import {
  encryptAttachment,
  noteParent,
  noteSignatureStatus,
  signNote,
  type AttachmentOut,
  type NoteOut,
} from "./client";

const R = "00000000-0000-0000-0000-000000000001";
const N = "00000000-0000-0000-0000-000000000002";
const key = new Uint8Array(32).fill(5);
const KEY_ID = "rec:1:1";
let me: { publicKey: Uint8Array; privateKey: Uint8Array };

beforeAll(async () => {
  await ready;
  me = newKeypair();
});
beforeEach(() => {
  // Entorno node (libsodium y jsdom no comparten Uint8Array): un localStorage mínimo para pinSigner.
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
    clear: () => store.clear(),
  });
});

function attachment(
  nombre = "informe.pdf",
  content: Uint8Array = new TextEncoder().encode("%PDF-1.7 ..."),
): { listed: AttachmentOut; archivo: Uint8Array } {
  const parts = encryptAttachment(
    key,
    KEY_ID,
    R,
    nombre,
    content,
    noteParent(N),
    nombre.endsWith(".webm"),
  );
  const firma = sign(
    me.privateKey,
    attachmentMessage(R, N, null, parts.uid, b64d(parts.meta), parts.archivo),
  );
  const listed: AttachmentOut = {
    uid: parts.uid,
    meta: parts.meta,
    tamano: parts.archivo.length,
    fecha: "2026-11-24",
    nota: N,
    anexo: null,
    archivado: null,
    autor: 7,
    firma: b64e(firma),
    autor_firma_publica: b64e(signPublic(me.privateKey)),
  };
  return { listed, archivo: parts.archivo };
}

function note(adjuntos: AttachmentOut[], firma: string): NoteOut {
  return {
    uid: N,
    autor: 7,
    autor_nombre: "Ana",
    autor_cedula: "",
    plantilla: 1,
    version_plantilla: 1,
    rev: 1,
    sobre: b64e(new Uint8Array([1, 2, 3])),
    con_alerta: false,
    firmada: true,
    fecha_firma: "2026-11-24",
    sha256: null,
    firma_autor: firma,
    autor_firma_publica: b64e(signPublic(me.privateKey)),
    creada: "2026-11-24",
    actualizada: "2026-11-24",
    anexos: [],
    adjuntos,
  };
}

describe("la firma de la nota cubre sus adjuntos", () => {
  it("quitar un adjunto rompe la firma; una v1 no vale si hay adjuntos", () => {
    const [a, b] = [attachment().listed, attachment().listed];
    const sobre = b64e(new Uint8Array([1, 2, 3]));
    const firma = signNote(me.privateKey, R, N, 1, sobre, [a, b]);
    expect(noteSignatureStatus(note([b, a], firma), R)).toBe("ok"); // el orden no importa
    expect(noteSignatureStatus(note([a], firma), R)).toBe("mala");
    expect(
      noteSignatureStatus(note([a, { ...b, firma: a.firma }], firma), R),
    ).toBe("mala");
    const empty = signNote(me.privateKey, R, N, 1, sobre, []);
    expect(noteSignatureStatus(note([], empty), R)).toBe("ok");
    // v1: sola, vale; con adjuntos no, o quitarlos pasaría por v1.
    const v1 = b64e(sign(me.privateKey, noteMessage(R, N, 1, b64d(sobre))));
    expect(noteSignatureStatus(note([], v1), R)).toBe("ok");
    expect(noteSignatureStatus(note([a], v1), R)).toBe("mala");
  });
});

describe("bajar un adjunto revisa la firma de quien lo subió", () => {
  it("un archivo cambiado no se entrega", async () => {
    const { listed, archivo } = attachment();
    const other = encryptAttachment(
      key,
      KEY_ID,
      R,
      "otro.pdf",
      new TextEncoder().encode("%PDF-1.7 otro"),
      noteParent(N),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(other.archivo as BlobPart)),
    );
    const keys = new Map([[KEY_ID, key]]);
    await expect(downloadAttachment(keys, R, listed)).rejects.toBeInstanceOf(
      AttachmentSignatureError,
    );
    // Otra pública para el mismo autor (la base la cambió): tampoco.
    const swapped = {
      ...listed,
      autor_firma_publica: b64e(signPublic(newKeypair().privateKey)),
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(archivo as BlobPart)),
    );
    await expect(downloadAttachment(keys, R, swapped)).rejects.toBeInstanceOf(
      AttachmentSignatureError,
    );
  });
});

describe("bajar audio revisa que decodifique (fase 13h)", () => {
  const webm = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81]);

  it("con firma de audio pero contenido que no decodifica no se entrega", async () => {
    stubDecoder(false);
    const { listed, archivo } = attachment("sesion.webm", webm);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(archivo as BlobPart)),
    );
    const createObjectURL = vi.fn();
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL: vi.fn() });
    await expect(
      downloadAttachment(new Map([[KEY_ID, key]]), R, listed),
    ).rejects.toBeInstanceOf(FileTypeError);
    expect(createObjectURL).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

describe("escuchar el audio guardado (fase 13g)", () => {
  const webm = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81]);
  const keys = () => new Map([[KEY_ID, key]]);

  it("devuelve una URL blob del audio descifrado, solo en memoria", async () => {
    stubDecoder(true);
    const { listed, archivo } = attachment("sesion.webm", webm);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(archivo as BlobPart)));
    const createObjectURL = vi.fn<(b: Blob) => string>(() => "blob:audio");
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL: vi.fn() });
    expect(await playAttachment(keys(), R, listed)).toBe("blob:audio");
    const blob = createObjectURL.mock.calls[0][0];
    expect(blob.type).toBe("audio/webm");
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(webm);
    vi.unstubAllGlobals();
  });

  it("lo que no decodifica no se reproduce", async () => {
    stubDecoder(false);
    const { listed, archivo } = attachment("sesion.webm", webm);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(archivo as BlobPart)));
    const createObjectURL = vi.fn();
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL: vi.fn() });
    await expect(playAttachment(keys(), R, listed)).rejects.toBeInstanceOf(FileTypeError);
    expect(createObjectURL).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
