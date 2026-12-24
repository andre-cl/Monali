//! Qué se agenda y dónde: los tipos de cita, y los consultorios con sus salas. Todo va en sobres, también el
//! precio; en claro solo queda el identificador.

use rusqlite::{ErrorCode, params};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};

use crate::base::{Boveda, simple};
use crate::bitacora::Accion;
use crate::{Error, Resultado, dinero, llaves};

/// Las pruebas psicológicas que puede aplicar un tipo de cita: la clave y el nombre de `content/assessments`.
pub const PRUEBAS: [(&str, &str); 3] =
    [("gad7", "GAD-7 (ansiedad)"), ("pcl5", "PCL-5 (estrés postraumático)"), ("phq9", "PHQ-9 (depresión)")];

/// Con los nombres de Monali.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Modalidad {
    /// Siempre lleva sala.
    #[default]
    Presencial,
    /// Nunca lleva sala.
    EnLinea,
    /// Con sala es presencial; sin sala, en línea.
    Ambas,
}

impl Modalidad {
    pub const TODAS: [Self; 3] = [Self::Presencial, Self::EnLinea, Self::Ambas];
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Tipo {
    /// Vacío: es nuevo.
    #[serde(skip)]
    pub uid: String,
    pub nombre: String,
    /// En minutos.
    pub duracion: i64,
    /// En centavos.
    pub precio: i64,
    /// `#RRGGBB`.
    pub color: String,
    pub modalidad: Modalidad,
    /// La clave de la prueba que se aplica, o vacía.
    pub prueba: String,
    /// Si se puede agendar. No se borran: las citas que ya hay lo siguen usando.
    pub activo: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Consultorio {
    /// Vacío: es nuevo.
    #[serde(skip)]
    pub uid: String,
    pub nombre: String,
    pub direccion: String,
    /// `guardar_consultorio` no las toca.
    #[serde(skip)]
    pub salas: Vec<Sala>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Sala {
    /// Vacío: es nueva.
    #[serde(skip)]
    pub uid: String,
    pub nombre: String,
}

impl Tipo {
    fn limpio(&self) -> Resultado<Self> {
        let t = Self { nombre: self.nombre.trim().into(), ..self.clone() };
        let color = t.color.strip_prefix('#').unwrap_or_default();
        let bien = [
            (!t.nombre.is_empty(), "tipo_nombre"),
            ((5..=480).contains(&t.duracion), "tipo_duracion"),
            ((0..=dinero::MAXIMO).contains(&t.precio), "precio"),
            (color.len() == 6 && color.bytes().all(|c| c.is_ascii_hexdigit()), "tipo_color"),
            (t.prueba.is_empty() || PRUEBAS.iter().any(|(clave, _)| *clave == t.prueba), "tipo_prueba"),
        ];
        bien.into_iter().find(|(bien, _)| !bien).map_or(Ok(t), |(_, codigo)| Err(Error::Dato(codigo)))
    }
}

pub(crate) fn contexto(tabla: &str, uid: &str) -> String {
    format!("lite:{tabla}:{uid}")
}

impl Boveda {
    /// Todos por nombre, también los que ya no se ofrecen.
    pub fn tipos(&self) -> Resultado<Vec<Tipo>> {
        let mut tipos: Vec<_> = self.sobres("tipo")?.into_iter().map(|(uid, t)| Tipo { uid, ..t }).collect();
        tipos.sort_by_cached_key(|t| simple(&t.nombre));
        Ok(tipos)
    }

    /// Lo crea o lo cambia, y devuelve su uid. Las citas que ya hay conservan su hora de fin; si no se han
    /// completado, su precio es el nuevo.
    pub fn guardar_tipo(&self, tipo: &Tipo) -> Resultado<String> {
        let tipo = tipo.limpio()?;
        self.juntos(|| {
            let (uid, accion) = if tipo.uid.is_empty() {
                (llaves::uid(), Accion::TipoAlta)
            } else {
                (tipo.uid.clone(), Accion::TipoEditar)
            };
            let sobre = self.cifrar_json(&tipo, &contexto("tipo", &uid))?;
            let sql = if tipo.uid.is_empty() {
                "INSERT INTO tipo VALUES (?1, ?2)"
            } else {
                "UPDATE tipo SET sobre = ?2 WHERE uid = ?1"
            };
            self.uno(sql, params![uid, sobre])?;
            self.registrar(accion, &uid, &[])?;
            Ok(uid)
        })
    }

    /// Los consultorios por nombre, cada uno con sus salas.
    pub fn consultorios(&self) -> Resultado<Vec<Consultorio>> {
        let mut consultorios = vec![];
        for (uid, c) in self.sobres::<Consultorio>("consultorio")? {
            let mut consulta = self.con.prepare("SELECT uid, sobre FROM sala WHERE consultorio = ?")?;
            let mut filas = consulta.query([&uid])?;
            let mut salas = vec![];
            while let Some(f) = filas.next()? {
                let uid: String = f.get(0)?;
                let s: Sala = self.abrir_json(&f.get::<_, Vec<u8>>(1)?, &contexto("sala", &uid))?;
                salas.push(Sala { uid, ..s });
            }
            salas.sort_by_cached_key(|s| simple(&s.nombre));
            consultorios.push(Consultorio { uid, salas, ..c });
        }
        consultorios.sort_by_cached_key(|c| simple(&c.nombre));
        Ok(consultorios)
    }

    /// Crea el consultorio o cambia su nombre y su dirección, y devuelve su uid.
    pub fn guardar_consultorio(&self, c: &Consultorio) -> Resultado<String> {
        let (nombre, direccion) = (c.nombre.trim().to_owned(), c.direccion.trim().to_owned());
        if nombre.is_empty() {
            return Err(Error::Dato("consultorio_nombre"));
        }
        self.juntos(|| {
            let nuevo = c.uid.is_empty();
            let uid = if nuevo { llaves::uid() } else { c.uid.clone() };
            let limpio = Consultorio { nombre, direccion, ..Consultorio::default() };
            let sobre = self.cifrar_json(&limpio, &contexto("consultorio", &uid))?;
            let sql = if nuevo {
                "INSERT INTO consultorio VALUES (?1, ?2)"
            } else {
                "UPDATE consultorio SET sobre = ?2 WHERE uid = ?1"
            };
            self.uno(sql, params![uid, sobre])?;
            let accion = if nuevo { Accion::ConsultorioAlta } else { Accion::ConsultorioEditar };
            self.registrar(accion, &uid, &[])?;
            Ok(uid)
        })
    }

    /// Crea una sala en ese consultorio o le cambia el nombre, y devuelve su uid.
    pub fn guardar_sala(&self, consultorio: &str, sala: &Sala) -> Resultado<String> {
        let nombre = sala.nombre.trim().to_owned();
        if nombre.is_empty() {
            return Err(Error::Dato("sala_nombre"));
        }
        self.juntos(|| {
            let nueva = sala.uid.is_empty();
            let uid = if nueva { llaves::uid() } else { sala.uid.clone() };
            let sobre = self.cifrar_json(&Sala { nombre, ..Sala::default() }, &contexto("sala", &uid))?;
            let sql = if nueva {
                "INSERT INTO sala SELECT ?1, uid, ?3 FROM consultorio WHERE uid = ?2"
            } else {
                "UPDATE sala SET sobre = ?3 WHERE uid = ?1 AND consultorio = ?2"
            };
            self.uno(sql, params![uid, consultorio, sobre])?;
            self.registrar(if nueva { Accion::SalaAlta } else { Accion::SalaEditar }, &uid, &[])?;
            Ok(uid)
        })
    }

    /// Con sus salas. Si alguna ya tuvo citas no se borra nada.
    pub fn borrar_consultorio(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            en_uso(self.con.execute("DELETE FROM sala WHERE consultorio = ?", [uid]))?;
            self.uno("DELETE FROM consultorio WHERE uid = ?", [uid])?;
            self.registrar(Accion::ConsultorioBaja, uid, &[])
        })
    }

    pub fn borrar_sala(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            if en_uso(self.con.execute("DELETE FROM sala WHERE uid = ?", [uid]))? == 0 {
                return Err(Error::NoEsta);
            }
            self.registrar(Accion::SalaBaja, uid, &[])
        })
    }

    /// Ejecuta algo que debe tocar justo una fila.
    pub(crate) fn uno(&self, sql: &str, datos: impl rusqlite::Params) -> Resultado<()> {
        if self.con.execute(sql, datos)? == 1 { Ok(()) } else { Err(Error::NoEsta) }
    }

    fn sobres<T: DeserializeOwned>(&self, tabla: &str) -> Resultado<Vec<(String, T)>> {
        let mut consulta = self.con.prepare(&format!("SELECT uid, sobre FROM {tabla}"))?;
        let mut filas = consulta.query([])?;
        let mut out = vec![];
        while let Some(f) = filas.next()? {
            let uid: String = f.get(0)?;
            let dato = self.abrir_json(&f.get::<_, Vec<u8>>(1)?, &contexto(tabla, &uid))?;
            out.push((uid, dato));
        }
        Ok(out)
    }
}

/// Una relación que lo impide es que ya tiene citas.
fn en_uso(borrado: rusqlite::Result<usize>) -> Resultado<usize> {
    borrado.map_err(|e| match e.sqlite_error_code() {
        Some(ErrorCode::ConstraintViolation) => Error::Dato("conflicto"),
        _ => e.into(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pruebas::{agenda, codigo, crear, lunes};

    fn pareja() -> Tipo {
        Tipo {
            uid: String::new(),
            nombre: " Pareja ".into(),
            duracion: 80,
            precio: 120_000,
            color: "#AA3366".into(),
            modalidad: Modalidad::Presencial,
            prueba: String::new(),
            activo: true,
        }
    }

    /// Como `test_appointment_types` y `test_appointment_type_that_applies_a_test` de Monali.
    #[test]
    fn un_tipo_de_cita_se_crea_se_cambia_y_dice_que_esta_mal() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let uid = b.guardar_tipo(&pareja()).unwrap();
        let creado = b.tipos().unwrap().remove(0);
        assert_eq!(creado, Tipo { uid: uid.clone(), nombre: "Pareja".into(), ..pareja() });
        type Cambio = fn(&mut Tipo);
        let casos: [(Cambio, &str); 11] = [
            (|t| t.nombre = " ".into(), "tipo_nombre"),
            (|t| t.duracion = 4, "tipo_duracion"),
            (|t| t.duracion = 481, "tipo_duracion"),
            (|t| t.precio = -1, "precio"),
            (|t| t.precio = dinero::MAXIMO + 1, "precio"),
            (|t| t.color = "rojo".into(), "tipo_color"),
            (|t| t.color = "#12345".into(), "tipo_color"),
            (|t| t.color = "#12345ñ".into(), "tipo_color"),
            (|t| t.prueba = "soap".into(), "tipo_prueba"), // una plantilla de nota no es una prueba
            (|t| t.prueba = "no_hay".into(), "tipo_prueba"),
            (|t| t.uid = "nadie".into(), "no_esta"),
        ];
        for (cambio, esperado) in casos {
            let mut malo = pareja();
            cambio(&mut malo);
            assert_eq!(codigo(b.guardar_tipo(&malo)), esperado);
        }
        assert_eq!(b.tipos().unwrap().len(), 1);
        for modalidad in Modalidad::TODAS {
            let cambiado = Tipo { modalidad, prueba: "phq9".into(), activo: false, ..creado.clone() };
            assert_eq!(b.guardar_tipo(&cambiado).unwrap(), uid);
            assert_eq!(b.tipos().unwrap(), [cambiado]);
        }
        let json =
            serde_json::to_value([Modalidad::Presencial, Modalidad::EnLinea, Modalidad::Ambas]).unwrap();
        assert_eq!(json, serde_json::json!(["presencial", "en_linea", "ambas"]));
    }

    #[test]
    fn las_pruebas_son_las_de_monali() {
        let archivos = [
            include_str!("../../../content/assessments/gad7.yaml"),
            include_str!("../../../content/assessments/pcl5.yaml"),
            include_str!("../../../content/assessments/phq9.yaml"),
        ];
        for (archivo, (clave, nombre)) in archivos.into_iter().zip(PRUEBAS) {
            let v: serde_yaml::Value = serde_yaml::from_str(archivo).unwrap();
            assert_eq!((v["clave"].as_str(), v["nombre"]["es"].as_str()), (Some(clave), Some(nombre)));
        }
    }

    /// Como `test_room_with_appointments_cannot_be_deleted` de Monali.
    #[test]
    fn un_consultorio_con_citas_no_se_borra() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        let b = &a.b;
        let antes = b.consultorios().unwrap();
        assert_eq!(
            antes[0].salas.iter().map(|s| &s.nombre).collect::<Vec<_>>(),
            ["Sala 0", "Sala 1", "Sala 2"]
        );
        let mut pedido = a.pedido(lunes(0, 10, 0));
        pedido.estado = crate::citas::Estado::Cancelada;
        b.agendar(&pedido).unwrap();
        assert_eq!(codigo(b.borrar_sala(&a.salas[0])), "conflicto");
        assert_eq!(codigo(b.borrar_consultorio(&antes[0].uid)), "conflicto");
        assert_eq!(b.consultorios().unwrap(), antes, "ni una sala menos");
        b.borrar_sala(&a.salas[2]).unwrap();
        assert_eq!(codigo(b.borrar_sala(&a.salas[2])), "no_esta");
        assert_eq!(b.consultorios().unwrap()[0].salas.len(), 2);

        // Uno sin citas sí se borra, con sus salas; y cada cosa se cambia en su lugar.
        let otro =
            Consultorio { nombre: " Anexo ".into(), direccion: " Calle 5 ".into(), ..Default::default() };
        let uid = b.guardar_consultorio(&otro).unwrap();
        let sala = b.guardar_sala(&uid, &Sala { nombre: "Uno".into(), ..Default::default() }).unwrap();
        b.guardar_sala(&uid, &Sala { uid: sala.clone(), nombre: "Jardín".into() }).unwrap();
        let vista = b.consultorios().unwrap().remove(0);
        assert_eq!((vista.nombre.as_str(), vista.direccion.as_str()), ("Anexo", "Calle 5"));
        assert_eq!(vista.salas, [Sala { uid: sala.clone(), nombre: "Jardín".into() }]);
        for (malo, esperado) in [
            (codigo(b.guardar_consultorio(&Consultorio::default())), "consultorio_nombre"),
            (codigo(b.guardar_sala(&uid, &Sala::default())), "sala_nombre"),
            (codigo(b.guardar_sala("nadie", &Sala { nombre: "x".into(), ..Default::default() })), "no_esta"),
            (codigo(b.guardar_sala(&antes[0].uid, &Sala { uid: sala, nombre: "x".into() })), "no_esta"),
            (codigo(b.guardar_consultorio(&Consultorio { uid: "nadie".into(), ..otro })), "no_esta"),
            (codigo(b.borrar_consultorio("nadie")), "no_esta"),
        ] {
            assert_eq!(malo, esperado);
        }
        b.borrar_consultorio(&uid).unwrap();
        assert_eq!(b.consultorios().unwrap().len(), 1);
    }
}
