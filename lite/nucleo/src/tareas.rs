//! Las tareas de un expediente. Qué hay que hacer va cifrado; la fecha límite y el estado, en claro, como en
//! `backend/apps/records/notes.py`. No se borran: se cancelan.

use jiff::civil::Date;
use rusqlite::{OptionalExtension, params};

use crate::base::{Boveda, ahora};
use crate::bitacora::Accion;
use crate::expediente::Parte;
use crate::llaves::Uid;
use crate::notas::leer_uid;
use crate::{Error, Resultado};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Estado {
    #[default]
    Pendiente,
    Hecha,
    Cancelada,
}

impl Estado {
    pub const TODOS: [Self; 3] = [Self::Pendiente, Self::Hecha, Self::Cancelada];

    /// Como se guarda, igual que en Monali.
    pub fn codigo(self) -> &'static str {
        ["pendiente", "hecha", "cancelada"][self as usize]
    }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Tarea {
    /// Vacío: es nueva.
    pub uid: String,
    pub expediente: String,
    /// `None` si no abre.
    pub descripcion: Option<String>,
    pub fecha_limite: Option<Date>,
    pub estado: Estado,
}

impl Tarea {
    /// Pasó su fecha y sigue pendiente.
    pub fn vencida(&self, hoy: Date) -> bool {
        self.estado == Estado::Pendiente && self.fecha_limite.is_some_and(|fecha| fecha < hoy)
    }
}

impl Boveda {
    /// Las de un expediente: por fecha límite, y al final las que no tienen. Queda en la bitácora.
    pub fn tareas(&self, expediente: &str) -> Resultado<Vec<Tarea>> {
        self.juntos(|| {
            let llave = self.llave_de(expediente)?.1;
            let mut consulta = self.con.prepare(
                "SELECT uid, rev, sobre, fecha_limite, estado FROM tarea WHERE expediente = ?
                 ORDER BY fecha_limite IS NULL, fecha_limite, creada, uid",
            )?;
            let filas = consulta.query_map([expediente], |f| {
                let (sobre, fecha, estado): (Vec<u8>, Option<String>, String) =
                    (f.get(2)?, f.get(3)?, f.get(4)?);
                Ok((f.get::<_, String>(0)?, f.get(1)?, sobre, fecha, estado))
            })?;
            let mut tareas = vec![];
            for fila in filas {
                let (uid, rev, sobre, fecha, estado) = fila?;
                let claro = llave.abrir(Parte::Tarea { uid: &leer_uid(&uid)?, rev }, &sobre).ok();
                tareas.push(Tarea {
                    uid,
                    expediente: expediente.into(),
                    descripcion: claro.and_then(|c| String::from_utf8(c.to_vec()).ok()),
                    fecha_limite: fecha.and_then(|f| f.parse().ok()),
                    estado: Estado::TODOS.into_iter().find(|e| e.codigo() == estado).unwrap_or_default(),
                });
            }
            self.registrar(Accion::TareaListar, expediente, &[("resultados", tareas.len() as i64)])?;
            Ok(tareas)
        })
    }

    /// Crea una tarea o la cambia, y devuelve su uid.
    pub fn guardar_tarea(&self, tarea: &Tarea) -> Resultado<String> {
        let descripcion = tarea.descripcion.as_deref().unwrap_or_default().trim();
        if descripcion.is_empty() {
            return Err(Error::Dato("tarea_vacia"));
        }
        self.juntos(|| {
            let (llave, fecha) = (self.llave_de(&tarea.expediente)?.1, ahora());
            let (uid, rev) = if tarea.uid.is_empty() {
                (Uid::nuevo(), 1)
            } else {
                let consulta = "SELECT rev FROM tarea WHERE uid = ? AND expediente = ?";
                let rev =
                    self.con.query_row(consulta, [&tarea.uid, &tarea.expediente], |f| f.get::<_, u32>(0));
                (leer_uid(&tarea.uid)?, rev.optional()?.ok_or(Error::NoEsta)? + 1)
            };
            let sobre = llave.cifrar(Parte::Tarea { uid: &uid, rev }, descripcion.as_bytes());
            let uid = uid.to_string();
            self.con.execute(
                "INSERT INTO tarea VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?7) ON CONFLICT DO UPDATE
                 SET rev = ?3, sobre = ?4, fecha_limite = ?5, estado = ?6, actualizada = ?7",
                params![
                    uid,
                    tarea.expediente,
                    rev,
                    sobre,
                    tarea.fecha_limite.map(|f| f.to_string()),
                    tarea.estado.codigo(),
                    fecha
                ],
            )?;
            self.registrar(
                Accion::TareaGuardar,
                &uid,
                &[("rev", rev.into()), ("estado", tarea.estado as i64)],
            )?;
            Ok(uid)
        })
    }
}

#[cfg(test)]
mod tests {
    use jiff::civil::date;

    use super::*;
    use crate::pruebas::{codigo, llena, paciente};

    #[test]
    fn una_tarea_se_crea_se_cambia_y_no_se_mueve() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let e = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
        let hoy = date(2026, 5, 10);
        let nueva = |descripcion: &str, fecha_limite| Tarea {
            expediente: e.clone(),
            descripcion: Some(descripcion.into()),
            fecha_limite,
            ..Tarea::default()
        };
        assert_eq!(codigo(b.guardar_tarea(&nueva(" \n", None))), "tarea_vacia");
        b.guardar_tarea(&nueva("sin fecha", None)).unwrap();
        b.guardar_tarea(&nueva("después", Some(date(2026, 5, 11)))).unwrap();
        let uid = b.guardar_tarea(&nueva(" antes ", Some(date(2026, 5, 9)))).unwrap();
        let ver = || {
            let tareas = b.tareas(&e).unwrap();
            tareas.iter().map(|t| t.descripcion.clone().unwrap()).collect::<Vec<_>>()
        };
        assert_eq!(ver(), ["antes", "después", "sin fecha"]);
        let tareas = b.tareas(&e).unwrap();
        assert_eq!(tareas.iter().map(|t| t.vencida(hoy)).collect::<Vec<_>>(), [true, false, false]);
        assert!(!tareas[0].vencida(date(2026, 5, 9)), "el mismo día todavía no");

        // Cada cambio es otra revisión, con otro sobre; hecha o cancelada ya no se vence.
        for (rev, estado) in [(2, Estado::Hecha), (3, Estado::Cancelada), (4, Estado::Pendiente)] {
            assert_eq!(b.guardar_tarea(&Tarea { estado, ..tareas[0].clone() }).unwrap(), uid);
            let consulta = "SELECT rev, estado FROM tarea WHERE uid = ?";
            let fila: (i64, String) =
                b.con.query_row(consulta, [&uid], |f| Ok((f.get(0)?, f.get(1)?))).unwrap();
            assert_eq!(fila, (rev, estado.codigo().to_owned()));
            let vista = b.tareas(&e).unwrap().remove(0);
            assert_eq!((vista.estado, vista.vencida(hoy)), (estado, estado == Estado::Pendiente));
        }
        // Un sobre de otra revisión no abre, y no esconde a las demás.
        b.con.execute("UPDATE tarea SET rev = 9 WHERE uid = ?", [&uid]).unwrap();
        assert_eq!(b.tareas(&e).unwrap()[0].descripcion, None);
        assert_eq!(b.tareas(&e).unwrap().len(), 3);
        // Ni se guarda desde otro expediente.
        let otro = b.guardar_paciente(&paciente()).unwrap();
        let otro = b.nuevo_expediente(&[&otro.uid]).unwrap();
        assert_eq!(codigo(b.guardar_tarea(&Tarea { expediente: otro, ..tareas[0].clone() })), "no_esta");
        let ultimo = b.eventos(&Default::default(), 99).unwrap();
        let guardar = ultimo.iter().find(|e| e.accion == "tareas.guardar").unwrap();
        assert_eq!((&guardar.objeto, guardar.datos.as_str()), (&uid, r#"{"estado":0,"rev":4}"#));
    }
}
