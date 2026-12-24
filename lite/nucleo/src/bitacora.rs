//! La bitácora: qué se hizo y cuándo, sin nombres ni texto clínico, como `backend/apps/audit`.
//!
//! Cada evento lleva un HMAC que cubre al anterior, con una llave derivada de la bóveda: quien solo
//! tiene el archivo no puede rehacer la cadena. El último evento se apunta además en el archivo
//! `ancla`: sin eso, borrar los del final no se notaría. Y en un testigo fuera de la carpeta: sin eso, no
//! se notaría que alguien regresó la base y el ancla a una copia vieja (`testigo.rs`).

use std::path::{Path, PathBuf};

use rusqlite::{Connection, OptionalExtension, params};
use zeroize::Zeroizing;

use crate::llaves::{hex, subllave};
use crate::sodio::{self, Llave};
use crate::testigo::Testigo;
use crate::{Resultado, disco};

/// Lo que queda registrado. Los códigos son los de Monali donde la acción es la misma.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Accion {
    Alta,
    Entrar,
    Recuperar,
    CambiarClave,
    CambiarKit,
    Bloquear,
    Perfil,
    Ajustes,
    Migrar,
    Cie10,
    Respaldar,
    RespaldoFallido,
    Restaurar,
    VerBitacora,
    Verificar,
    /// El ancla no cuadraba con la base: faltan eventos, o la base es una copia vieja.
    Cortada,
    /// El testigo de fuera de la carpeta no estaba o no era nuestro: con él no se pudo comparar.
    SinTestigo,
    PacienteAlta,
    PacienteEditar,
    PacienteVer,
    PacienteListar,
    PacienteParecido,
    PacienteArchivar,
    PacienteDesarchivar,
    PacienteBloquear,
    ExpedienteAlta,
    ExpedienteVer,
    ExpedienteSeccion,
    ExpedienteHistorial,
    ExpedientePdf,
    /// Lo que se lleva escrito de una sección, sin versión todavía.
    ExpedienteBorrador,
    Adjuntar,
    AdjuntoDescarga,
    AdjuntoArchivar,
    /// Uno de algo que todavía no se firma. En Monali esos se archivan.
    AdjuntoQuitar,
    TareaListar,
    TareaGuardar,
    NotaBorrador,
    NotaListar,
    NotaFirmada,
    NotaDescartar,
    NotaAnexo,
    PlantillaAlta,
    PlantillaVersion,
    PlantillaArchivar,
    PlantillaPredeterminada,
    /// Las incluidas cambiaron con el programa.
    PlantillaIncluida,
    CitaAlta,
    /// Reagendar o cambiar de estado.
    CitaEditar,
    AgendaVer,
    Serie,
    SerieCancelar,
    /// El horario semanal, el descanso y los festivos.
    Disponibilidad,
    Excepcion,
    ExcepcionBaja,
    TipoAlta,
    TipoEditar,
    ConsultorioAlta,
    ConsultorioEditar,
    ConsultorioBaja,
    SalaAlta,
    SalaEditar,
    SalaBaja,
    PagoListar,
    PagoAlta,
    PagoAnular,
    PagoRecibo,
    GastoListar,
    GastoAlta,
    GastoEditar,
    GastoBorrar,
    Finanzas,
}

/// Código de cada acción, y si cambia algo que haya que respaldar.
const ACCIONES: [(Accion, &str, bool); 72] = [
    (Accion::Alta, "cuenta.alta", true),
    (Accion::Entrar, "auth.login", false),
    (Accion::Recuperar, "auth.recuperacion", true),
    (Accion::CambiarClave, "auth.contrasena", true),
    (Accion::CambiarKit, "auth.kit", true),
    (Accion::Bloquear, "auth.bloqueo", false),
    (Accion::Perfil, "cuenta.perfil", true),
    (Accion::Ajustes, "cuenta.ajustes", true),
    (Accion::Migrar, "cuenta.migrar", true),
    (Accion::Cie10, "cuenta.cie10", true),
    (Accion::Respaldar, "respaldo.crear", false),
    (Accion::RespaldoFallido, "respaldo.error", false),
    (Accion::Restaurar, "respaldo.restaurar", false),
    (Accion::VerBitacora, "bitacora.ver", false),
    (Accion::Verificar, "bitacora.verificar", false),
    (Accion::Cortada, "bitacora.cortada", false),
    (Accion::SinTestigo, "bitacora.sin_testigo", false),
    (Accion::PacienteAlta, "pacientes.alta", true),
    (Accion::PacienteEditar, "pacientes.editar", true),
    (Accion::PacienteVer, "pacientes.ver", false),
    (Accion::PacienteListar, "pacientes.listar", false),
    (Accion::PacienteParecido, "pacientes.posible_duplicado", false),
    (Accion::PacienteArchivar, "pacientes.archivar", true),
    (Accion::PacienteDesarchivar, "pacientes.desarchivar", true),
    (Accion::PacienteBloquear, "pacientes.bloqueo", true),
    (Accion::ExpedienteAlta, "expedientes.alta", true),
    (Accion::ExpedienteVer, "expedientes.ver", false),
    (Accion::ExpedienteSeccion, "expedientes.seccion", true),
    (Accion::ExpedienteHistorial, "expedientes.historial", false),
    (Accion::ExpedientePdf, "expedientes.pdf", false),
    (Accion::ExpedienteBorrador, "expedientes.borrador", true),
    (Accion::Adjuntar, "expedientes.adjunto", true),
    (Accion::AdjuntoDescarga, "expedientes.adjunto_descarga", false),
    (Accion::AdjuntoArchivar, "expedientes.adjunto_archivar", true),
    (Accion::AdjuntoQuitar, "expedientes.adjunto_quitar", true),
    (Accion::TareaListar, "tareas.listar", false),
    (Accion::TareaGuardar, "tareas.guardar", true),
    (Accion::NotaBorrador, "notas.borrador", true),
    (Accion::NotaListar, "notas.listar", false),
    (Accion::NotaFirmada, "notas.firmada", true),
    (Accion::NotaDescartar, "notas.borrar_borrador", true),
    (Accion::NotaAnexo, "notas.anexo", true),
    (Accion::PlantillaAlta, "plantillas.alta", true),
    (Accion::PlantillaVersion, "plantillas.version", true),
    (Accion::PlantillaArchivar, "plantillas.archivar", true),
    (Accion::PlantillaPredeterminada, "plantillas.predeterminada", true),
    (Accion::PlantillaIncluida, "plantillas.incluida", true),
    (Accion::CitaAlta, "agenda.alta", true),
    (Accion::CitaEditar, "agenda.editar", true),
    (Accion::AgendaVer, "agenda.listar", false),
    (Accion::Serie, "agenda.serie", true),
    (Accion::SerieCancelar, "agenda.serie_cancelar", true),
    (Accion::Disponibilidad, "agenda.disponibilidad", true),
    (Accion::Excepcion, "agenda.excepcion", true),
    (Accion::ExcepcionBaja, "agenda.excepcion_baja", true),
    (Accion::TipoAlta, "agenda.tipo_alta", true),
    (Accion::TipoEditar, "agenda.tipo_editar", true),
    (Accion::ConsultorioAlta, "consultorios.alta", true),
    (Accion::ConsultorioEditar, "consultorios.editar", true),
    (Accion::ConsultorioBaja, "consultorios.baja", true),
    (Accion::SalaAlta, "salas.alta", true),
    (Accion::SalaEditar, "salas.editar", true),
    (Accion::SalaBaja, "salas.baja", true),
    (Accion::PagoListar, "pago.listar", false),
    (Accion::PagoAlta, "pago.alta", true),
    (Accion::PagoAnular, "pago.anular", true),
    (Accion::PagoRecibo, "pago.recibo", false),
    (Accion::GastoListar, "gasto.listar", false),
    (Accion::GastoAlta, "gasto.alta", true),
    (Accion::GastoEditar, "gasto.editar", true),
    (Accion::GastoBorrar, "gasto.borrar", true),
    (Accion::Finanzas, "finanzas.resumen", false),
];

impl Accion {
    pub fn codigo(self) -> &'static str {
        ACCIONES.iter().find(|(a, ..)| *a == self).map_or("", |(_, codigo, _)| codigo)
    }
}

/// Los códigos de las acciones que cambian algo.
pub(crate) fn cambios() -> impl Iterator<Item = &'static str> {
    ACCIONES.iter().filter(|(_, _, cambia)| *cambia).map(|(_, codigo, _)| *codigo)
}

#[derive(Clone, Debug, PartialEq)]
pub struct Evento {
    pub id: i64,
    /// Milisegundos UTC.
    pub momento: i64,
    pub accion: String,
    /// El uid de lo que se tocó, o vacío.
    pub objeto: String,
    /// JSON con números: versiones, conteos.
    pub datos: String,
}

#[derive(Default)]
pub struct Filtro<'a> {
    /// Lo que va antes del punto: `pacientes`, `auth`… Vacío: todos.
    pub grupo: &'a str,
    /// Milisegundos UTC, `[desde, hasta)`.
    pub desde: Option<i64>,
    pub hasta: Option<i64>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Estado {
    /// La cadena está completa, con tantos eventos.
    Integra(i64),
    /// Este evento se cambió, o antes de él se borró o se movió otro.
    Alterada(i64),
    /// Este evento avisa que, cuando se escribió, la base ya no traía el que señalaba el ancla o el testigo.
    Cortada(i64),
    /// La cadena está completa, con tantos eventos, pero no se pudo comparar con el testigo: no se sabe si
    /// alguien regresó toda la carpeta a una copia vieja.
    SinTestigo(i64),
}

/// Lo que dice un renglón firmado de la base que se tiene.
pub(crate) enum Senal {
    /// Su evento está, y es el mismo.
    Buena,
    /// Es nuestro, pero su evento falta o es otro.
    Falta(i64),
    /// No lo firmó esta bóveda.
    Ajena,
}

const ANCLA: &str = "ancla";
const TESTIGO: &str = "testigo";

pub(crate) struct Bitacora {
    llave: Zeroizing<Llave>,
    ancla: PathBuf,
}

impl Bitacora {
    pub(crate) fn nueva(boveda: &Llave, dir: &Path) -> Self {
        Self { llave: subllave(boveda, "lite:bitacora:v1"), ancla: dir.join("ancla") }
    }

    fn hash(&self, previo: &[u8], e: &Evento) -> [u8; 32] {
        let evento = serde_json::json!([e.id, e.momento, e.accion, e.objeto, e.datos]).to_string();
        sodio::hmac_sha256(&self.llave, &[previo, evento.as_bytes()].concat())
    }

    /// El primer evento de una base: todavía no hay ancla que revisar.
    pub(crate) fn empezar(&self, con: &Connection, accion: Accion) -> Resultado<()> {
        self.insertar(con, accion, "", &[])
    }

    /// Dentro de la transacción de lo que se está registrando; después del commit va `anclar`.
    pub(crate) fn agregar(
        &self,
        con: &Connection,
        accion: Accion,
        objeto: &str,
        datos: &[(&str, i64)],
    ) -> Resultado<()> {
        // El evento nuevo movería el ancla y taparía lo que falta: antes queda escrito que faltaba.
        if let Some(esperado) = self.falta(con)? {
            self.insertar(con, Accion::Cortada, "", &[("ancla", esperado)])?;
            // El resto de la transacción no debe avisar otra vez. Si se deshace, el aviso se repite luego.
            self.anclar(con)?;
        }
        self.insertar(con, accion, objeto, datos)
    }

    fn insertar(
        &self,
        con: &Connection,
        accion: Accion,
        objeto: &str,
        datos: &[(&str, i64)],
    ) -> Resultado<()> {
        let (id, previo) = ultimo(con)?;
        let datos: serde_json::Map<_, _> = datos.iter().map(|(k, v)| ((*k).into(), (*v).into())).collect();
        let e = Evento {
            id: id + 1,
            momento: jiff::Timestamp::now().as_millisecond(),
            accion: accion.codigo().into(),
            objeto: objeto.into(),
            datos: serde_json::Value::Object(datos).to_string(),
        };
        con.execute(
            "INSERT INTO evento VALUES (?, ?, ?, ?, ?, ?)",
            params![e.id, e.momento, e.accion, e.objeto, e.datos, self.hash(&previo, &e)],
        )?;
        Ok(())
    }

    /// `evento hash hmac`. El HMAC evita que quien borró eventos escriba un ancla a su medida. `para`: el
    /// ancla, que cualquiera puede copiar, no sirve como testigo.
    fn renglon(&self, para: &str, id: i64, hash: &str) -> String {
        let texto = format!("{id} {hash}");
        let hmac = sodio::hmac_sha256(&self.llave, format!("{para} {texto}").as_bytes());
        format!("{texto} {}\n", hex(&hmac))
    }

    pub(crate) fn anclar(&self, con: &Connection) -> Resultado<()> {
        let (id, hash) = ultimo(con)?;
        disco::escribir(&self.ancla, self.renglon(ANCLA, id, &hex(&hash)).as_bytes())
    }

    /// Cómo se llama el apunte de esta cuenta en el testigo: siempre igual, y no dice de quién es.
    pub(crate) fn nombre_testigo(&self) -> String {
        hex(&sodio::hmac_sha256(&self.llave, TESTIGO.as_bytes())[..16])
    }

    /// Guarda el último evento en el testigo. `true` si pudo.
    pub(crate) fn renovar(&self, con: &Connection, testigo: &dyn Testigo) -> Resultado<bool> {
        let (id, hash) = ultimo(con)?;
        Ok(testigo.escribir(&self.nombre_testigo(), &self.renglon(TESTIGO, id, &hex(&hash))))
    }

    pub(crate) fn comparar(&self, con: &Connection, testigo: &str) -> Resultado<Senal> {
        let mut partes = testigo.split(' ');
        let (id, hash) = (partes.next().and_then(|id| id.parse().ok()), partes.next());
        let (Some(id), Some(hash)) = (id, hash) else { return Ok(Senal::Ajena) };
        if self.renglon(TESTIGO, id, hash) != testigo {
            return Ok(Senal::Ajena);
        }
        Ok(if hash_de(con, id)?.is_some_and(|h| hex(&h) == hash) { Senal::Buena } else { Senal::Falta(id) })
    }

    /// El evento que señala el ancla, si ya no está en la base (0 si no hay ancla o no es nuestra). Un
    /// apagón justo después del commit la deja un evento atrás: sigue siendo buena.
    fn falta(&self, con: &Connection) -> Resultado<Option<i64>> {
        let ancla = std::fs::read_to_string(&self.ancla).unwrap_or_default();
        let id = ancla.split(' ').next().and_then(|id| id.parse::<i64>().ok()).unwrap_or(0);
        Ok(match hash_de(con, id)? {
            Some(hash) if self.renglon(ANCLA, id, &hex(&hash)) == ancla => None,
            _ => Some(id),
        })
    }

    pub(crate) fn verificar(&self, con: &Connection) -> Resultado<Estado> {
        let (mut previo, mut total, mut cortada) = (vec![], 0, None);
        let mut consulta =
            con.prepare("SELECT id, momento, accion, objeto, datos, hash FROM evento ORDER BY id")?;
        let mut filas = consulta.query([])?;
        while let Some(fila) = filas.next()? {
            let (e, hash) = (evento(fila)?, fila.get::<_, Vec<u8>>(5)?);
            if self.hash(&previo, &e)[..] != hash {
                return Ok(Estado::Alterada(e.id));
            }
            if e.accion == Accion::Cortada.codigo() {
                cortada = cortada.or(Some(e.id));
            }
            (previo, total) = (hash, total + 1);
        }
        Ok(cortada.map_or(Estado::Integra(total), Estado::Cortada))
    }
}

fn hash_de(con: &Connection, id: i64) -> Resultado<Option<Vec<u8>>> {
    Ok(con.query_row("SELECT hash FROM evento WHERE id = ?", [id], |f| f.get(0)).optional()?)
}

fn ultimo(con: &Connection) -> Resultado<(i64, Vec<u8>)> {
    let fila = con.query_row("SELECT id, hash FROM evento ORDER BY id DESC LIMIT 1", [], |f| {
        Ok((f.get(0)?, f.get(1)?))
    });
    Ok(fila.optional()?.unwrap_or_default())
}

fn evento(f: &rusqlite::Row<'_>) -> rusqlite::Result<Evento> {
    Ok(Evento { id: f.get(0)?, momento: f.get(1)?, accion: f.get(2)?, objeto: f.get(3)?, datos: f.get(4)? })
}

/// Los más recientes primero, hasta `limite`.
pub(crate) fn listar(con: &Connection, filtro: &Filtro<'_>, limite: u32) -> Resultado<Vec<Evento>> {
    let mut consulta = con.prepare(
        "SELECT id, momento, accion, objeto, datos FROM evento
         WHERE (?1 = '' OR substr(accion, 1, length(?1) + 1) = ?1 || '.')
           AND momento >= COALESCE(?2, momento) AND (?3 IS NULL OR momento < ?3)
         ORDER BY id DESC LIMIT ?4",
    )?;
    let filas = consulta.query_map(params![filtro.grupo, filtro.desde, filtro.hasta, limite], evento)?;
    Ok(filas.collect::<Result<_, _>>()?)
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;
    use std::fs;

    use super::*;
    use crate::base::Boveda;
    use crate::pruebas::{CLAVE, abre, crear, llena};

    /// Corre SQL directo en la base cerrada, sin los triggers, y dice qué encuentra Lite al volver.
    fn tras(sql: &str) -> Estado {
        let dir = tempfile::tempdir().unwrap();
        drop(llena(dir.path()));
        a_mano(dir.path(), sql);
        abre(dir.path(), CLAVE).unwrap().verificar_bitacora().unwrap()
    }

    fn a_mano(dir: &Path, sql: &str) {
        let con = Connection::open(dir.join("expedientes.sqlite3")).unwrap();
        con.execute_batch(
            "DROP TRIGGER evento_no_update; DROP TRIGGER evento_no_delete; DROP TRIGGER evento_en_orden",
        )
        .unwrap();
        con.execute_batch(sql).unwrap();
    }

    // llena: 1 cuenta.alta, 2 pacientes.alta, 3 expedientes.alta, 4 notas.borrador, 5 agenda.alta.

    #[test]
    fn sin_tocarla_esta_integra() {
        assert_eq!(tras(""), Estado::Integra(7), "más entrar y verificar");
    }

    #[test]
    fn cambiar_borrar_mover_o_agregar_un_evento_se_detecta() {
        for columna in ["momento = momento + 1", "accion = 'auth.login'", "objeto = 'x'", "datos = '{}'"] {
            assert_eq!(
                tras(&format!("UPDATE evento SET {columna} WHERE id = 4")),
                Estado::Alterada(4),
                "{columna}"
            );
        }
        assert_eq!(tras("UPDATE evento SET hash = zeroblob(32) WHERE id = 5"), Estado::Alterada(5));
        assert_eq!(tras("DELETE FROM evento WHERE id = 1"), Estado::Alterada(2));
        assert_eq!(tras("DELETE FROM evento WHERE id = 3"), Estado::Alterada(4));
        let recorrido = "DELETE FROM evento WHERE id = 3; UPDATE evento SET id = id - 1 WHERE id > 3";
        assert_eq!(tras(recorrido), Estado::Alterada(3));
        let cambio = "UPDATE evento SET id = -1 WHERE id = 2; UPDATE evento SET id = 2 WHERE id = 3; \
                      UPDATE evento SET id = 3 WHERE id = -1";
        assert_eq!(tras(cambio), Estado::Alterada(2));
        let inventado = "INSERT INTO evento VALUES (6, 0, 'pacientes.ver', '', '{}', zeroblob(32))";
        assert_eq!(tras(inventado), Estado::Alterada(6));
    }

    #[test]
    fn borrar_los_ultimos_se_detecta_por_el_ancla_y_queda_escrito() {
        assert_eq!(tras("DELETE FROM evento WHERE id > 4"), Estado::Cortada(5));
        assert_eq!(tras("DELETE FROM evento"), Estado::Cortada(1));

        let dir = tempfile::tempdir().unwrap();
        drop(llena(dir.path()));
        a_mano(dir.path(), "DELETE FROM evento WHERE id > 3");
        drop(abre(dir.path(), CLAVE).unwrap());
        let b = abre(dir.path(), CLAVE).unwrap();
        // El ancla ya señala otro evento, pero el aviso se quedó en la cadena, y una sola vez.
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::Cortada(4));
        let avisos = b.eventos(&Filtro { grupo: "bitacora", ..Filtro::default() }, 9).unwrap();
        let avisos: Vec<_> = avisos.iter().filter(|e| e.accion == "bitacora.cortada").collect();
        assert_eq!((avisos.len(), avisos[0].datos.as_str()), (1, r#"{"ancla":5}"#));
    }

    #[test]
    fn tambien_se_detecta_con_la_app_abierta() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        a_mano(dir.path(), "DELETE FROM evento WHERE id > 4");
        b.ver_paciente(&p.uid).unwrap();
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::Cortada(5));
    }

    #[test]
    fn un_ancla_borrada_inventada_o_de_otra_base_no_vale() {
        let dir = tempfile::tempdir().unwrap();
        let ancla = dir.path().join("ancla");
        let con_ancla = |poner: &dyn Fn()| {
            let _ = fs::remove_file(dir.path().join("expedientes.sqlite3"));
            drop(llena(dir.path()));
            poner();
            abre(dir.path(), CLAVE).unwrap().verificar_bitacora().unwrap()
        };
        let cortada = Estado::Cortada(6);
        assert_eq!(con_ancla(&|| ()), Estado::Integra(7));
        assert_eq!(con_ancla(&|| fs::remove_file(&ancla).unwrap()), cortada);
        assert_eq!(con_ancla(&|| fs::write(&ancla, "").unwrap()), cortada);
        assert_eq!(con_ancla(&|| fs::write(&ancla, [0xff, 0xfe]).unwrap()), cortada);
        let otra = tempfile::tempdir().unwrap();
        drop(llena(otra.path()));
        assert_eq!(
            con_ancla(&|| fs::write(&ancla, fs::read(otra.path().join("ancla")).unwrap()).unwrap()),
            cortada
        );
        // Quien tiene la base conoce los hash, pero no puede firmar un ancla más corta.
        let corta = || {
            a_mano(dir.path(), "DELETE FROM evento WHERE id > 4");
            let con = Connection::open(dir.path().join("expedientes.sqlite3")).unwrap();
            let hash = ultimo(&con).unwrap().1;
            let hmac = fs::read_to_string(&ancla).unwrap().split(' ').nth(2).unwrap().to_owned();
            fs::write(&ancla, format!("4 {} {hmac}", hex(&hash))).unwrap();
        };
        assert_eq!(con_ancla(&corta), Estado::Cortada(5));
    }

    #[test]
    fn volver_solo_la_base_a_una_copia_vieja_se_detecta() {
        let dir = tempfile::tempdir().unwrap();
        let (base, copia) = (dir.path().join("expedientes.sqlite3"), dir.path().join("vieja"));
        drop(llena(dir.path()));
        fs::copy(&base, &copia).unwrap();
        drop(abre(dir.path(), CLAVE).unwrap());
        fs::copy(&copia, &base).unwrap();
        assert_eq!(abre(dir.path(), CLAVE).unwrap().verificar_bitacora().unwrap(), Estado::Cortada(6));
    }

    #[test]
    fn un_ancla_un_evento_atras_es_buena() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let antes = fs::read(dir.path().join("ancla")).unwrap();
        b.registrar(Accion::Ajustes, "", &[]).unwrap();
        fs::write(dir.path().join("ancla"), antes).unwrap();
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::Integra(3));
    }

    #[test]
    fn solo_se_puede_agregar() {
        let dir = tempfile::tempdir().unwrap();
        let (b, _) = llena(dir.path());
        for sql in [
            "UPDATE evento SET momento = 0 WHERE id = 1",
            "DELETE FROM evento WHERE id = 5",
            "INSERT INTO evento VALUES (9, 0, 'x', '', '{}', x'00')",
            "INSERT OR REPLACE INTO evento VALUES (2, 0, 'x', '', '{}', x'00')",
        ] {
            let error = b.con.execute(sql, []).unwrap_err().to_string();
            assert!(error.contains("solo insercion"), "{sql}: {error}");
        }
    }

    #[test]
    fn se_filtra_por_grupo_y_por_fecha() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let lista = |b: &Boveda, f: Filtro<'_>| -> Vec<i64> {
            b.eventos(&f, 100).unwrap().into_iter().map(|e| e.id).collect()
        };
        let todo = b.eventos(&Filtro::default(), 100).unwrap();
        assert_eq!(todo.iter().map(|e| e.id).collect::<Vec<_>>(), [5, 4, 3, 2, 1]);
        assert_eq!((todo[3].objeto.as_str(), todo[1].datos.as_str()), (p.uid.as_str(), r#"{"rev":1}"#));
        assert_eq!(b.eventos(&Filtro::default(), 2).unwrap().len(), 2);
        assert_eq!(lista(&b, Filtro { grupo: "pacientes", ..Filtro::default() }), [2]);
        assert_eq!(lista(&b, Filtro { grupo: "paciente", ..Filtro::default() }), [0; 0]);
        let (primero, ultimo) = (Some(todo[4].momento), Some(todo[0].momento + 1));
        assert_eq!(lista(&b, Filtro { desde: primero, hasta: ultimo, ..Filtro::default() }).len(), 5);
        assert_eq!(lista(&b, Filtro { desde: ultimo, ..Filtro::default() }), [0; 0]);
        assert_eq!(lista(&b, Filtro { hasta: primero, ..Filtro::default() }), [0; 0]);
    }

    #[test]
    fn cada_accion_tiene_un_codigo_distinto() {
        let codigos: BTreeSet<_> = ACCIONES.iter().map(|(_, codigo, _)| *codigo).collect();
        assert_eq!(codigos.len(), ACCIONES.len());
        assert!(ACCIONES.iter().all(|(a, codigo, _)| a.codigo() == *codigo && codigo.contains('.')));
    }
}
