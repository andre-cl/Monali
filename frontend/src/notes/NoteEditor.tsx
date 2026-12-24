import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Button, Form, Heading } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate, useParams } from "react-router";

import { ApiError, api } from "../api/client";
import { BackIcon } from "../app/icons";
import { keyring } from "../crypto/keyring";
import {
  NoteError,
  alerted,
  checkNote,
  decryptAddendum,
  decryptNote,
  empty,
  encryptAddendum,
  encryptNote,
  missingFields,
  noteSignatureStatus,
  signNote,
  type NoteExtra,
  type NoteOut,
  type NoteValues,
  type TemplateDefinition,
} from "../records/client";
import { AttachmentList } from "../records/AttachmentList";
import { Markdown } from "../records/pages/Markdown";
import { PdfButtons } from "../pdf/PdfButtons";
import { writeError } from "../records/pages/errors";
import "../records/pages/record.css";
import { keyOf, usePatientNames, useRecord } from "../records/useRecord";
import { Floating } from "../ui/Floating";
import { formatDateTime, formatTime } from "../ui/format";
import { avisar, avisarError } from "../ui/avisos";
import { LoadError, Notice, Skeleton } from "../ui/forms";
import { useReadOnly } from "../ui/readOnly";
import "../ui/ui.css";
import "./notes.css";
import "../ai/ia.css";
import { useLabel } from "./label";
import { TemplateFields } from "./TemplateFields";

interface TemplateListItem {
  id: number;
  nombre: string | Record<string, string>;
  version: number;
  predeterminada: boolean;
}
interface TemplateVersion {
  id: number;
  version: number;
  definicion: TemplateDefinition;
}

const AUTOSAVE_MS = 1500;

export function NoteEditor() {
  const { t } = useTranslation();
  const { uid = "", nota = "nueva" } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const client = useQueryClient();
  const readOnly = useReadOnly();
  const record = useRecord(uid);
  const names = usePatientNames(record.detail.data?.pacientes ?? []);
  const [openedAt] = useState(() => new Date().toISOString());
  const [noteUid] = useState(() =>
    nota === "nueva" ? crypto.randomUUID() : nota,
  );
  const notes = useQuery({
    queryKey: ["notas", uid],
    queryFn: () => api<NoteOut[]>(`/api/expedientes/${uid}/notas`),
  });
  const note = notes.data?.find((n) => n.uid === noteUid);
  const templates = useQuery({
    queryKey: ["plantillas"],
    queryFn: () => api<TemplateListItem[]>("/api/plantillas"),
  });
  const [chosen, setChosen] = useState<number | null>(null);
  const templateId =
    chosen ??
    note?.plantilla ??
    templates.data?.find((x) => x.predeterminada)?.id ??
    templates.data?.[0]?.id;
  // La nota se abre con la versión con que se escribió; al cambiar de plantilla, la vigente.
  const ownVersion =
    note && templateId === note.plantilla ? note.version_plantilla : null;
  const version = useQuery({
    queryKey: ["plantilla", templateId, ownVersion ?? "vigente"],
    queryFn: () =>
      api<TemplateVersion>(
        ownVersion
          ? `/api/plantillas/${templateId}/versiones/${ownVersion}`
          : `/api/plantillas/${templateId}`,
      ),
    enabled: templateId !== undefined,
  });
  const [values, setValues] = useState<NoteValues>({});
  // Transcripción y marca de IA (fase 13e): se reenvían en cada guardado o se perderían.
  const [extra, setExtra] = useState<NoteExtra>({});
  const [rev, setRev] = useState(0);
  const [sobre, setSobre] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [confirmSign, setConfirmSign] = useState(false);
  // Tras pedir firmar con huecos, la lista de lo que falta se queda y se encoge al llenar.
  const [showMissing, setShowMissing] = useState(false);
  const [signedNow, setSignedNow] = useState<string | null>(null);
  const missingRef = useRef<HTMLDivElement>(null);
  const signedRef = useRef<HTMLParagraphElement>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [pendingTemplate, setPendingTemplate] = useState<number | null>(null);
  const [addendum, setAddendum] = useState("");
  const loadedRev = useRef(-1);

  const label = useLabel();

  // Cargar (o recargar tras un conflicto) lo que hay en el servidor.
  useEffect(() => {
    if (!note || note.rev <= loadedRev.current) return;
    const key = keyOf(record.keys, note.sobre);
    if (!key) return;
    loadedRev.current = note.rev;
    const content = decryptNote(key, uid, note.uid, note.rev, note.sobre);
    setValues(content.campos);
    setExtra({ transcripcion: content.transcripcion, ia: content.ia });
    setRev(note.rev);
    setSobre(note.sobre);
    setDirty(false);
  }, [note, record.keys, uid]);

  const definition = version.data?.definicion;
  const latest = record.latest;
  const missing =
    showMissing && definition ? missingFields(definition, values) : [];

  // Al firmar, la confirmación se ve arriba y se lee: no queda fuera de pantalla.
  useEffect(() => {
    if (signedNow && note?.firmada) signedRef.current?.focus();
  }, [signedNow, note?.firmada]);

  const save = async (): Promise<string | null> => {
    if (!definition || !latest || templateId === undefined || !version.data)
      return null;
    setError("");
    try {
      checkNote(definition, values, false);
    } catch (e) {
      if (e instanceof NoteError)
        setError(
          t("nota.invalido", {
            campo: label(
              definition.campos.find((f) => f.id === e.field)?.etiqueta,
            ),
          }),
        );
      return null;
    }
    setSaving(true);
    try {
      const body = encryptNote(
        latest.key,
        latest.keyId,
        uid,
        noteUid,
        rev + 1,
        definition,
        values,
        {
          templateId,
          templateVersion: version.data.version,
          complete: false,
        },
        extra,
      );
      await api(`/api/expedientes/${uid}/notas/${noteUid}`, {
        method: "PUT",
        body,
      });
      loadedRev.current = rev + 1;
      setRev(rev + 1);
      setSobre(body.sobre);
      setDirty(false);
      setSavedAt(new Date().toISOString());
      // Sin esto, al volver al expediente la lista en caché no trae el borrador.
      void client.invalidateQueries({ queryKey: ["notas", uid] });
      if (nota === "nueva")
        navigate(`/expedientes/${uid}/notas/${noteUid}`, { replace: true });
      return body.sobre;
    } catch (e) {
      avisarError(
        e instanceof ApiError && e.code === "version"
          ? t("nota.conflicto")
          : writeError(e, t),
      );
      loadedRev.current = -1; // que el efecto vuelva a cargar lo del servidor
      await client.invalidateQueries({ queryKey: ["notas", uid] });
      return null;
    } finally {
      setSaving(false);
    }
  };

  // Autoguardado cifrado: al dejar de escribir un momento.
  useEffect(() => {
    if (!dirty) return;
    const timer = setTimeout(() => void save(), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  });

  if (record.detail.isPending || notes.isPending || templates.isPending)
    return <Skeleton />;
  const failed = [record.detail, notes, templates].find((q) => q.isError);
  if (failed) return <LoadError error={failed.error} onRetry={() => void failed.refetch()} />;
  const detail = record.detail.data;
  if (!detail) return <Skeleton />;
  const signed = Boolean(note?.firmada);
  const me = keyring.current();
  const editable =
    !signed &&
    !readOnly &&
    latest !== null &&
    (!note || note.autor === me?.userId);
  const set = (field: string, value: unknown) => {
    setValues((v) => ({ ...v, [field]: value }));
    setDirty(true);
  };

  const sign = async () => {
    if (!definition || !me) return;
    setError("");
    try {
      checkNote(definition, values, true);
    } catch (e) {
      if (e instanceof NoteError)
        setError(
          t("nota.falta", {
            campo: label(
              definition.campos.find((f) => f.id === e.field)?.etiqueta,
            ),
          }),
        );
      setConfirmSign(false);
      return;
    }
    const current = dirty || !sobre ? await save() : sobre;
    if (!current) return;
    const savedRev = dirty || !sobre ? rev + 1 : rev;
    try {
      await api(`/api/expedientes/${uid}/notas/${noteUid}/firmar`, {
        method: "POST",
        body: {
          rev: savedRev,
          firma: signNote(
            me.privateKey,
            uid,
            noteUid,
            savedRev,
            current,
            note?.adjuntos ?? [],
          ),
        },
      });
      setSignedNow(new Date().toISOString());
      await client.invalidateQueries({ queryKey: ["notas", uid] });
    } catch (e) {
      avisarError(writeError(e, t));
    } finally {
      setConfirmSign(false);
    }
  };

  // Antes de preguntar «¿firmar?», decir todo lo que falta de una vez.
  const askSign = () => {
    if (!definition) return;
    setError("");
    if (missingFields(definition, values).length) {
      avisarError(t("mensajes.faltanCampos"));
      setShowMissing(true);
      setConfirmSign(false);
      requestAnimationFrame(() => missingRef.current?.focus());
      return;
    }
    setShowMissing(false);
    setConfirmSign(true);
  };

  const focusField = (id: string) => {
    const el = document.getElementById(`campo-${id}`);
    const target = el?.matches("input, select, textarea, [contenteditable]")
      ? el
      : el?.querySelector<HTMLElement>(
          "input, select, textarea, [contenteditable]",
        );
    target?.focus();
  };

  const discard = async () => {
    await api(`/api/expedientes/${uid}/notas/${noteUid}`, {
      method: "DELETE",
    }).catch(() => undefined);
    await client.invalidateQueries({ queryKey: ["notas", uid] });
    avisar(t("mensajes.borradorDescartado"));
    navigate(`/expedientes/${uid}`);
  };

  const addAddendum = async () => {
    if (!latest || !addendum.trim()) return;
    setError("");
    try {
      await api(`/api/expedientes/${uid}/notas/${noteUid}/anexos`, {
        method: "POST",
        body: encryptAddendum(latest.key, latest.keyId, uid, noteUid, addendum),
      });
      setAddendum("");
      await client.invalidateQueries({ queryKey: ["notas", uid] });
      avisar(t("mensajes.anexoAgregado"));
    } catch (e) {
      avisarError(writeError(e, t));
    }
  };

  const changeTemplate = (id: number) => {
    setPendingTemplate(null);
    setChosen(id);
    setValues({});
    if (note) setDirty(true); // guardar el borrador con la plantilla nueva
  };
  const pickTemplate = (id: number) =>
    Object.values(values).every(empty)
      ? changeTemplate(id)
      : setPendingTemplate(id);

  const status = note && signed ? noteSignatureStatus(note, uid) : null;
  const templateName = label(
    templates.data?.find((x) => x.id === templateId)?.nombre,
  );
  const addendumKey = (s: string) => keyOf(record.keys, s);
  // A los anexos cualquiera con acceso les adjunta, como a la nota firmada se le agregan anexos.
  const canAddToAddenda = !readOnly && latest !== null;
  const refreshAttachments = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["notas", uid] }),
      client.invalidateQueries({ queryKey: ["expediente", uid] }),
    ]);

  return (
    <section aria-labelledby="titulo" className="nota" data-firmada={signed}>
      <div className="encabezado">
        <div>
          <Button
            className="volver-texto"
            // 'default' = se abrió la URL directo: no hay a dónde regresar en la app.
            onPress={() =>
              location.key !== "default"
                ? navigate(-1)
                : navigate(`/expedientes/${uid}`)
            }
          >
            <BackIcon />
            {t("nota.volver")}
          </Button>
          <h1 id="titulo">
            {names.length
              ? names.join(" · ")
              : note
                ? t("nota.titulo")
                : t("nota.nueva")}
          </h1>
          <p className="detalle">
            {/* Firmada, ya no hay selector: la plantilla se dice aquí. */}
            {!editable && templateName && `${templateName} · `}
            {t("nota.creada", {
              fecha: formatDateTime(note?.creada ?? openedAt),
            })}
          </p>
          {editable && (
            <p className="plantilla-chica">
              <label htmlFor="plantilla">{t("nota.plantilla")}</label>
              <select
                id="plantilla"
                value={templateId ?? ""}
                onChange={(e) => pickTemplate(Number(e.target.value))}
              >
                {templates.data?.map((x) => (
                  <option key={x.id} value={x.id}>
                    {label(x.nombre)}
                  </option>
                ))}
              </select>
            </p>
          )}
        </div>
        <p className="estado-guardado" aria-live="polite">
          {signed && note?.fecha_firma
            ? t("nota.firmada", { fecha: formatDateTime(note.fecha_firma) })
            : saving
              ? t("nota.guardando")
              : savedAt
                ? t("nota.guardado", { hora: formatTime(savedAt) })
                : note
                  ? t("nota.guardado", { hora: formatTime(note.actualizada) })
                  : t("nota.sinGuardar")}
        </p>
        {signed && (
          <PdfButtons
            detail={detail}
            keys={record.keys}
            tipos={["nota"]}
            nota={noteUid}
          />
        )}
      </div>
      {signedNow && signed && (
        <p
          className="aviso firmada-ahora"
          role="status"
          tabIndex={-1}
          ref={signedRef}
        >
          {t("nota.firmadaAhora", { hora: formatTime(signedNow) })}
        </p>
      )}
      {readOnly && !signed && <Notice>{t("nota.soloLectura")}</Notice>}
      {extra.ia && <p className="aviso">{t("ia.panel.verifica")}</p>}
      {status === "ok" && (
        <span className="etiqueta-estado">{t("expediente.notas.firmaOk")}</span>
      )}
      {signed && definition && (
        <Alerts definition={definition} values={values} />
      )}
      {status === "mala" && (
        <span className="etiqueta-estado" data-tono="alerta">
          {t("expediente.notas.firmaMala")}
        </span>
      )}
      <Form className="form campos-nota" onSubmit={(e) => e.preventDefault()}>
        {definition && (
          <TemplateFields
            definition={definition}
            values={values}
            onChange={set}
            editable={editable}
            invalid={missing}
          />
        )}
      </Form>
      {extra.transcripcion && (
        <details className="transcripcion">
          <summary>{t("nota.transcripcion")}</summary>
          <p className="ia-texto">{extra.transcripcion}</p>
        </details>
      )}
      {note && (editable || note.adjuntos.length > 0) && (
        <section className="adjuntos-nota" aria-labelledby="adjuntos-nota">
          <h2 id="adjuntos-nota" className="seccion-titulo">
            {t("nota.adjuntos")}
          </h2>
          {/* Firmada, la lista ya no cambia: lo nuevo va en un anexo (fase 9a). */}
          <AttachmentList
            uid={uid}
            keys={record.keys}
            latest={latest}
            items={note.adjuntos}
            owner={{ nota: noteUid }}
            canAdd={editable}
            canArchive={() => editable}
            inputId="adjunto-nota"
            onChanged={refreshAttachments}
          />
        </section>
      )}
      <Notice kind="error">{error}</Notice>
      {missing.length > 0 && (
        <div
          className="aviso-error faltan"
          role="alert"
          tabIndex={-1}
          ref={missingRef}
        >
          <p>{t("nota.faltanTitulo", { count: missing.length })}</p>
          <ul>
            {missing.map((id) => (
              <li key={id}>
                <a
                  href={`#campo-${id}`}
                  onClick={(e) => (e.preventDefault(), focusField(id))}
                >
                  {label(definition?.campos.find((f) => f.id === id)?.etiqueta)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {editable && (
        <div className="zona-firma">
          <p>{t("nota.firmarTexto")}</p>
          {confirmSign ? (
            <div className="acciones">
              <Button className="boton" onPress={() => void sign()}>
                {t("nota.firmarConfirmar")}
              </Button>
              <Button
                className="boton-secundario"
                onPress={() => setConfirmSign(false)}
              >
                {t("app.cancelar")}
              </Button>
            </div>
          ) : (
            <Button className="boton" onPress={askSign}>
              {t("nota.firmar")}
            </Button>
          )}
        </div>
      )}
      {/* Fuera del plano de firma: descartar no es una salida de firmar. */}
      {editable && (note || sobre) && (
        <p className="descartar">
          <Button
            className="boton-secundario"
            onPress={() => setConfirmDelete(true)}
          >
            {t("nota.borrar")}
          </Button>
        </p>
      )}
      <Confirm
        open={confirmDelete}
        title={t("nota.borrarConfirmar")}
        text={t("nota.borrarAviso")}
        action={t("nota.borrar")}
        onConfirm={() => void discard()}
        onClose={() => setConfirmDelete(false)}
      />
      <Confirm
        open={pendingTemplate !== null}
        title={t("nota.cambiarPlantillaConfirmar")}
        text={t("nota.cambiarPlantillaAviso")}
        action={t("nota.cambiarPlantilla")}
        onConfirm={() => changeTemplate(pendingTemplate!)}
        onClose={() => setPendingTemplate(null)}
      />
      {signed && note && (
        <section className="anexos" aria-labelledby="anexos">
          <h2 id="anexos" className="seccion-titulo">
            {t("nota.anexos")}
          </h2>
          <ol className="linea-tiempo">
            {note.anexos.map((a) => {
              const key = addendumKey(a.sobre);
              return (
                <li key={a.uid}>
                  <span className="detalle">{formatDateTime(a.fecha)}</span>
                  {key && (
                    <Markdown
                      source={decryptAddendum(
                        key,
                        uid,
                        noteUid,
                        a.uid,
                        a.sobre,
                      )}
                    />
                  )}
                  {(canAddToAddenda || a.adjuntos.length > 0) && (
                    <AttachmentList
                      uid={uid}
                      keys={record.keys}
                      latest={latest}
                      items={a.adjuntos}
                      owner={{ nota: noteUid, anexo: a.uid }}
                      canAdd={canAddToAddenda}
                      canArchive={() => canAddToAddenda}
                      inputId={`adjunto-anexo-${a.uid}`}
                      onChanged={refreshAttachments}
                    />
                  )}
                </li>
              );
            })}
          </ol>
          {canAddToAddenda && (
            <Form
              className="form"
              onSubmit={(e) => (e.preventDefault(), void addAddendum())}
            >
              <div className="campo">
                <label htmlFor="anexo">{t("nota.anexoTexto")}</label>
                <textarea
                  id="anexo"
                  rows={5}
                  value={addendum}
                  aria-describedby="anexo-ayuda"
                  onChange={(e) => setAddendum(e.target.value)}
                />
                {/* El botón espera texto: que se lea por qué está apagado. */}
                <p id="anexo-ayuda" className="detalle">
                  {t("nota.anexoAyuda")}
                </p>
              </div>
              <Button
                type="submit"
                className="boton-secundario"
                isDisabled={!addendum.trim()}
              >
                {t("nota.anexoGuardar")}
              </Button>
            </Form>
          )}
        </section>
      )}
    </section>
  );
}

/** En una nota firmada, qué campos dispararon alerta, junto a su estado de firma. */
function Alerts({
  definition,
  values,
}: {
  definition: TemplateDefinition;
  values: NoteValues;
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const names = definition.campos
    .filter((f) => f.alerta && !empty(values[f.id]) && alerted(f, values[f.id]))
    .map((f) => label(f.etiqueta));
  if (!names.length) return null;
  return (
    <span className="etiqueta-estado" data-tono="alerta">
      {t("nota.alertaEn", { campos: names.join(", ") })}
    </span>
  );
}

/** Confirmación en ventana flotante para lo que no se deshace. */
function Confirm(p: {
  open: boolean;
  title: string;
  text: string;
  action: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Floating
      open={p.open}
      onClose={p.onClose}
      role="alertdialog"
      className="confirmar"
    >
      <Heading slot="title">{p.title}</Heading>
      <p>{p.text}</p>
      <div className="acciones">
        <Button className="boton-secundario" onPress={p.onClose}>
          {t("app.cancelar")}
        </Button>
        <Button className="boton-peligro" onPress={p.onConfirm}>
          {p.action}
        </Button>
      </div>
    </Floating>
  );
}
