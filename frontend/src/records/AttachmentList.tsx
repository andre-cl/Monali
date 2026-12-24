import { useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { formatDate } from "../ui/format";
import { avisar, avisarError } from "../ui/avisos";
import { Empty, FileInput, Notice } from "../ui/forms";
import {
  AttachmentSignatureError,
  archiveAttachment,
  attachmentMeta,
  downloadAttachment,
  playAttachment,
  uploadAttachment,
  type AttachmentOwner,
} from "./attachments";
import type { AttachmentOut } from "./client";
import { FileTypeError } from "./filetype";
import { writeError } from "./pages/errors";

/** Lista de adjuntos con descargar, archivar y subir. La usan la pestaña Adjuntos y el editor de notas. */
export function AttachmentList(p: {
  uid: string;
  keys: Map<string, Uint8Array>;
  latest: { keyId: string; key: Uint8Array } | null;
  items: AttachmentOut[];
  /** A qué nota o anexo van los que se suban; sin dueño, sueltos del expediente. */
  owner?: AttachmentOwner;
  canAdd: boolean;
  canArchive: (a: AttachmentOut) => boolean;
  /** id del campo de archivo: único en la página (hay uno por anexo). */
  inputId: string;
  /** Texto extra junto a la fecha (p. ej. de qué nota es). */
  note?: (a: AttachmentOut) => string | null;
  onChanged: () => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  // Audio descifrado en memoria (fase 13g): uid del adjunto → URL blob:, revocadas al salir.
  const [playing, setPlaying] = useState<Record<string, string>>({});
  const urls = useRef<string[]>([]);
  useEffect(() => () => urls.current.forEach((url) => URL.revokeObjectURL(url)), []);
  const listen = async (a: AttachmentOut) => {
    const url = await playAttachment(p.keys, p.uid, a);
    if (!url) return;
    urls.current.push(url);
    setPlaying((now) => ({ ...now, [a.uid]: url }));
  };

  const run = async (action: () => Promise<unknown>, hecho = "", upload = false) => {
    setBusy(true);
    setUploading(upload);
    try {
      await action();
      await p.onChanged();
      avisar(hecho);
    } catch (e) {
      avisarError(
        e instanceof FileTypeError
          ? t("expediente.adjuntos.tipoMalo")
          : e instanceof AttachmentSignatureError
            ? t("expediente.adjuntos.firmaMala")
            : e instanceof ApiError && e.status === 413
              ? t("expediente.adjuntos.grande")
              : writeError(e, t),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="adjuntos">
      {p.items.length === 0 && <Empty>{t("expediente.adjuntos.sinAdjuntos")}</Empty>}
      <ul className="lista-simple">
        {p.items.map((a) => {
          const meta = attachmentMeta(p.keys, p.uid, a);
          const extra = p.note?.(a);
          return (
            <li key={a.uid} data-archivado={Boolean(a.archivado)}>
              <span>
                <strong>{meta?.nombre ?? "—"}</strong>
                <span className="detalle">
                  {" · "}
                  {formatDate(a.fecha)}
                  {extra && ` · ${extra}`}
                  {a.archivado &&
                    ` · ${t("expediente.adjuntos.archivado", { fecha: formatDate(a.archivado) })}`}
                </span>
              </span>
              <span className="acciones">
                {meta?.tipo.startsWith("audio/") && !playing[a.uid] && (
                  <Button
                    className="boton-secundario"
                    isDisabled={busy}
                    onPress={() => void run(() => listen(a))}
                  >
                    {t("expediente.adjuntos.escuchar")}
                  </Button>
                )}
                <Button
                  className="boton-secundario"
                  onPress={() =>
                    void run(() => downloadAttachment(p.keys, p.uid, a))
                  }
                >
                  {t("expediente.adjuntos.descargar")}
                </Button>
                {!a.archivado && p.canArchive(a) && (
                  <Button
                    className="boton-secundario"
                    isDisabled={busy}
                    onPress={() =>
                      void run(() => archiveAttachment(p.uid, a.uid), t("mensajes.adjuntoArchivado"))
                    }
                  >
                    {t("expediente.adjuntos.archivar")}
                  </Button>
                )}
              </span>
              {playing[a.uid] && (
                <audio
                  controls
                  src={playing[a.uid]}
                  aria-label={t("expediente.adjuntos.audio", { nombre: meta?.nombre })}
                />
              )}
            </li>
          );
        })}
      </ul>
      {p.canAdd && p.latest && (
        <div className="campo">
          <label htmlFor={p.inputId}>{t("expediente.adjuntos.subir")}</label>
          <FileInput
            id={p.inputId}
            accept="application/pdf,image/jpeg,image/png"
            disabled={busy}
            onChange={(e) => {
              const file = e.target.files?.[0];
              const latest = p.latest;
              if (file && latest)
                void run(
                  () => uploadAttachment(latest, p.uid, file, p.owner),
                  t("mensajes.adjuntoSubido"),
                  true,
                );
              e.target.value = "";
            }}
          />
        </div>
      )}
      <Notice>
        {busy && uploading ? t("expediente.adjuntos.subiendo") : ""}
      </Notice>
    </div>
  );
}
