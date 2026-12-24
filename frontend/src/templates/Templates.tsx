import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Checkbox, FileTrigger } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { api } from "../api/client";
import { canEditTemplates } from "../app/nav";
import { useMe } from "../app/session";
import { avisar, avisarError, mensajeError } from "../ui/avisos";
import { useLabel } from "../notes/label";
import { Empty, MenuSelect, Notice, Skeleton } from "../ui/forms";
import { useReadOnly } from "../ui/readOnly";
import "../ui/ui.css";
import "./templates.css";

export interface TemplateItem {
  id: number;
  clave: string;
  nombre: string | Record<string, string>;
  incluida: boolean;
  version: number;
  predeterminada: boolean;
}

export function Templates() {
  const { t } = useTranslation();
  const label = useLabel();
  const client = useQueryClient();
  const me = useMe();
  const readOnly = useReadOnly();
  const [archived, setArchived] = useState(false);
  // Notas o consentimientos (fase 9b): mismo versionado; los consentimientos no tienen predeterminada.
  const [kind, setKind] = useState("nota");
  const consent = kind === "consentimiento";
  const q = consent ? "?tipo=consentimiento" : "";
  const list = useQuery({
    queryKey: ["plantillas", archived, kind],
    queryFn: () =>
      api<TemplateItem[]>(
        `/api/plantillas?archivadas=${archived}&tipo=${kind}`,
      ),
  });
  const editor = canEditTemplates(me.data?.rol) && !readOnly;

  const makeDefault = async (id: number) => {
    await api("/api/plantillas/predeterminada", {
      method: "PUT",
      body: { plantilla: id },
    });
    await client.invalidateQueries({ queryKey: ["plantillas"] });
  };

  // Compartir: descarga el mismo YAML que guarda el servidor, el que otra instalación importa.
  const share = async (p: TemplateItem) => {
    try {
      const { fuente } = await api<{ fuente: string }>(`/api/plantillas/${p.id}?tipo=${kind}`);
      const archivo = `${p.clave}.yaml`;
      const url = URL.createObjectURL(new Blob([fuente], { type: "application/yaml" }));
      Object.assign(document.createElement("a"), { href: url, download: archivo }).click();
      URL.revokeObjectURL(url);
      avisar(t("plantillas.compartida", { archivo }));
    } catch (e) {
      avisarError(mensajeError(e, t));
    }
  };

  const importFile = async (files: FileList | null) => {
    const file = files?.[0];
    if (!file) return;
    try {
      const creada = await api<{ definicion: { nombre: TemplateItem["nombre"] } }>(`/api/plantillas?tipo=${kind}`, {
        method: "POST",
        body: { fuente: await file.text() },
      });
      avisar(t("plantillas.importada", { nombre: label(creada.definicion.nombre) }));
      await client.invalidateQueries({ queryKey: ["plantillas"] });
    } catch (e) {
      avisarError(mensajeError(e, t));
    }
  };

  return (
    <section aria-labelledby="titulo-plantillas">
      <div className="encabezado">
        <h1 id="titulo-plantillas">{t("plantillas.titulo")}</h1>
      </div>
      <p className="detalle">{t("plantillas.intro")}</p>
      <div className="filtros">
        <MenuSelect
          label={t("plantillas.tipo")}
          value={kind}
          options={[
            { id: "nota", label: t("plantillas.tipos.nota") },
            {
              id: "consentimiento",
              label: t("plantillas.tipos.consentimiento"),
            },
          ]}
          onChange={setKind}
        />
        <Checkbox
          className="casilla"
          isSelected={archived}
          onChange={setArchived}
        >
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t("plantillas.archivadas")}
        </Checkbox>
      </div>
      {list.isPending && <Skeleton />}
      {list.isError && <Notice kind="error">{t("app.error")}</Notice>}
      {list.data && list.data.length === 0 && <Empty>{t("plantillas.vacio")}</Empty>}
      {list.data && list.data.length > 0 && (
        <div
          className="tabla-desplazable"
          role="region"
          aria-label={t("plantillas.titulo")}
          tabIndex={0}
        >
          <table className="tabla">
            <thead>
              <tr>
                <th scope="col">{t("plantillas.nombre")}</th>
                <th scope="col">{t("plantillas.editarAccion")}</th>
                {!consent && (
                  <th scope="col">{t("plantillas.predeterminada")}</th>
                )}
                <th scope="col">{t("plantillas.compartir")}</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((p) => (
                <tr key={p.id}>
                  <td>{label(p.nombre)}</td>
                  <td>
                    {/* Las incluidas no se editan: «Editar» abre directo su copia. */}
                    <Link
                      className="boton-secundario"
                      to={
                        editor && p.incluida
                          ? `/plantillas/nueva?desde=${p.id}${consent ? "&tipo=consentimiento" : ""}`
                          : `/plantillas/${p.id}${q}`
                      }
                    >
                      {editor ? t("plantillas.editarAccion") : t("plantillas.ver")}
                      <span className="sr-only"> {label(p.nombre)}</span>
                    </Link>
                  </td>
                  {!consent && (
                    <td className="celda-predeterminada">
                      {p.predeterminada ? (
                        <span className="etiqueta-estado como-boton">
                          {t("plantillas.esPredeterminada")}
                        </span>
                      ) : (
                        !archived &&
                        !readOnly && (
                          <Button
                            className="boton-secundario"
                            onPress={() => void makeDefault(p.id)}
                          >
                            {t("plantillas.usarPorDefecto")}
                            <span className="sr-only"> {label(p.nombre)}</span>
                          </Button>
                        )
                      )}
                    </td>
                  )}
                  <td>
                    <Button className="boton-secundario" onPress={() => void share(p)}>
                      {t("plantillas.compartir")}
                      <span className="sr-only"> {label(p.nombre)}</span>
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editor && (
        <div className="acciones pie-lista">
          <Link className="boton" to={`/plantillas/nueva${q}`}>
            {t("plantillas.nueva")}
          </Link>
          <FileTrigger acceptedFileTypes={[".yaml", ".yml"]} onSelect={(f) => void importFile(f)}>
            <Button className="boton-secundario">{t("plantillas.importar")}</Button>
          </FileTrigger>
        </div>
      )}
    </section>
  );
}
