//! La ficha de cada paciente: identificación y contacto, como `backend/apps/patients`. Va entera en un sobre;
//! en claro solo quedan las fechas de alta, de archivo y de bloqueo.

use jiff::civil::Date;
use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};

use crate::base::{Boveda, ahora, simple};
use crate::bitacora::Accion;
use crate::pais::mx;
use crate::{Error, Resultado};

/// Con los nombres de Monali en el sobre.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Paciente {
    #[serde(skip)]
    pub uid: String,
    /// Milisegundos UTC. La pone `guardar_paciente`.
    #[serde(skip)]
    pub alta: i64,
    #[serde(skip)]
    pub archivado: Option<i64>,
    pub nombres: String,
    pub apellidos: String,
    pub fecha_nacimiento: Option<Date>,
    /// `F`, `M`, `X` o vacío.
    pub sexo: String,
    pub telefono: String,
    pub email: String,
    pub domicilio: String,
    /// El enlace fijo de sus sesiones en línea.
    pub liga: String,
    pub pais: mx::Ficha,
}

/// Lo que pasó al dar de alta.
pub enum Alta {
    Hecha(Box<Paciente>),
    /// No se guardó nada: podría ser una de estas personas.
    Parecidos(Vec<Paciente>),
}

fn correo_valido(correo: &str) -> bool {
    let Some((nombre, dominio)) = correo.split_once('@') else { return false };
    let partes = dominio.split('.');
    !nombre.is_empty()
        && !correo.contains(|c: char| c.is_whitespace() || c.is_control())
        && !dominio.contains('@')
        && partes.clone().count() > 1
        && partes.into_iter().all(|p| !p.is_empty())
}

impl Paciente {
    pub fn nombre(&self) -> String {
        format!("{} {}", self.nombres, self.apellidos)
    }

    /// Sin espacios de sobra y con todo válido, o qué campo está mal.
    pub fn limpio(&self) -> Resultado<Self> {
        let sin = |t: &str| t.trim().to_owned();
        let p = Self {
            nombres: sin(&self.nombres),
            apellidos: sin(&self.apellidos),
            telefono: sin(&self.telefono),
            email: sin(&self.email).to_lowercase(),
            domicilio: sin(&self.domicilio),
            liga: sin(&self.liga),
            pais: self.pais.limpia()?,
            ..self.clone()
        };
        if p.nombres.is_empty() || p.apellidos.is_empty() {
            return Err(Error::Dato("paciente_nombre"));
        }
        // «24/12/90» se lee como el año 90.
        if p.fecha_nacimiento.is_some_and(|f| f.year() < 1900) {
            return Err(Error::Dato("fecha"));
        }
        if !p.email.is_empty() && !correo_valido(&p.email) {
            return Err(Error::Dato("correo"));
        }
        if !p.liga.is_empty() && !p.liga.starts_with("https://") {
            return Err(Error::Dato("liga"));
        }
        Ok(p)
    }

    /// Si `buscado` está en su nombre, su contacto o su clave del país, sin importar mayúsculas ni acentos. El
    /// teléfono, también sin importar los espacios y guiones.
    pub fn coincide(&self, buscado: &str) -> bool {
        let digitos = |t: &str| t.chars().filter(char::is_ascii_digit).collect::<String>();
        let buscado = simple(buscado.trim());
        let numero = !buscado.contains(char::is_alphabetic) && !digitos(&buscado).is_empty();
        [&self.nombre(), &self.telefono, &self.email, self.pais.clave()]
            .iter()
            .any(|t| simple(t).contains(&buscado))
            || numero && digitos(&self.telefono).contains(&digitos(&buscado))
    }

    /// Podrían ser la misma persona: la misma clave del país, o el mismo nombre sin fechas de nacimiento que se
    /// contradigan.
    fn se_parece(&self, otro: &Self) -> bool {
        let plano = |p: &Self| {
            [&p.nombres, &p.apellidos].map(|t| simple(&t.split_whitespace().collect::<Vec<_>>().join(" ")))
        };
        let clave = self.pais.clave();
        let nacieron = self.fecha_nacimiento.zip(otro.fecha_nacimiento);
        (!clave.is_empty() && clave == otro.pais.clave())
            || (plano(self) == plano(otro) && nacieron.is_none_or(|(a, b)| a == b))
    }
}

fn contexto(uid: &str) -> String {
    format!("lite:paciente:{uid}")
}

impl Boveda {
    /// Uno nuevo, salvo que se parezca a alguien que ya está, aunque esté archivado. `aunque_se_parezca` lo crea
    /// de todos modos.
    pub fn dar_de_alta(&self, p: &Paciente, aunque_se_parezca: bool) -> Resultado<Alta> {
        let p = p.limpio()?;
        self.juntos(|| {
            if !aunque_se_parezca {
                let mut parecidos = self.pacientes()?;
                parecidos.retain(|otro| p.se_parece(otro));
                if !parecidos.is_empty() {
                    let datos = [("coincidencias", parecidos.len() as i64)];
                    self.registrar(Accion::PacienteParecido, "", &datos)?;
                    return Ok(Alta::Parecidos(parecidos));
                }
            }
            self.guardar_paciente(&p).map(|p| Alta::Hecha(Box::new(p)))
        })
    }

    /// Lo crea o lo cambia, y devuelve lo que quedó guardado. Uno archivado no se cambia.
    pub fn guardar_paciente(&self, p: &Paciente) -> Resultado<Paciente> {
        let p = p.limpio()?;
        self.juntos(|| {
            let sobre = self.cifrar_json(&p, &contexto(&p.uid))?;
            let consulta = "SELECT alta, archivado, bloqueado FROM paciente WHERE uid = ?";
            let fila = self.con.query_row(consulta, [&p.uid], |f| Ok((f.get(0)?, f.get(1)?, f.get(2)?)));
            match fila.optional()? {
                Some((_, _, Some::<i64>(_))) => Err(Error::NoEsta),
                Some((_, Some::<i64>(_), None)) => Err(Error::Dato("archivado")),
                Some((alta, None, None)) => {
                    self.con
                        .execute("UPDATE paciente SET sobre = ?2 WHERE uid = ?1", params![p.uid, sobre])?;
                    self.registrar(Accion::PacienteEditar, &p.uid, &[])?;
                    Ok(Paciente { alta, archivado: None, ..p })
                }
                None => {
                    let alta = ahora();
                    self.con.execute(
                        "INSERT INTO paciente (uid, sobre, alta) VALUES (?, ?, ?)",
                        params![p.uid, sobre, alta],
                    )?;
                    self.registrar(Accion::PacienteAlta, &p.uid, &[])?;
                    Ok(Paciente { alta, archivado: None, ..p })
                }
            }
        })
    }

    /// Todos por apellido, también los archivados; nunca los bloqueados. Se abren en memoria: la búsqueda no
    /// puede hacerse en SQL. Quien muestra la lista la registra (`Accion::PacienteListar`).
    pub fn pacientes(&self) -> Resultado<Vec<Paciente>> {
        let mut consulta = self.con.prepare("SELECT uid, sobre, alta, archivado FROM paciente_visible")?;
        let mut filas = consulta.query([])?;
        let mut out = vec![];
        while let Some(f) = filas.next()? {
            let uid: String = f.get(0)?;
            let p: Paciente = self.abrir_json(&f.get::<_, Vec<u8>>(1)?, &contexto(&uid))?;
            out.push(Paciente { uid, alta: f.get(2)?, archivado: f.get(3)?, ..p });
        }
        out.sort_by_cached_key(|p| simple(&format!("{} {}", p.apellidos, p.nombres)));
        Ok(out)
    }

    /// Lo guarda aparte, o lo vuelve a poner entre los activos. No borra nada.
    pub fn archivar(&self, paciente: &str, archivar: bool) -> Resultado<()> {
        self.juntos(|| {
            let cambiados = self.con.execute(
                "UPDATE paciente SET archivado = ?2 WHERE uid = ?1 AND bloqueado IS NULL",
                params![paciente, archivar.then(ahora)],
            )?;
            if cambiados == 0 {
                return Err(Error::NoEsta);
            }
            let accion = if archivar { Accion::PacienteArchivar } else { Accion::PacienteDesarchivar };
            self.registrar(accion, paciente, &[])
        })
    }

    /// La persona pidió cancelar sus datos (ARCO): ella, sus citas y sus expedientes dejan de verse. No se puede
    /// deshacer.
    ///
    /// shortcut: se conserva sin fecha de término; Monali lo suprime al vencer el plazo legal.
    pub fn bloquear_paciente(&self, paciente: &str, motivo: &str) -> Resultado<()> {
        self.juntos(|| {
            let motivo = self.cifrar(motivo.trim().as_bytes(), &format!("{}:bloqueo", contexto(paciente)));
            let cambiados = self.con.execute(
                "UPDATE paciente SET bloqueado = ?2, motivo = ?3 WHERE uid = ?1 AND bloqueado IS NULL",
                params![paciente, ahora(), motivo],
            )?;
            if cambiados == 0 {
                return Err(Error::NoEsta);
            }
            self.registrar(Accion::PacienteBloquear, paciente, &[])
        })
    }
}

#[cfg(test)]
mod tests {
    use jiff::civil::date;

    use super::*;
    use crate::adjuntos::Destino;
    use crate::citas::{Cada, Estado, Pedido};
    use crate::notas::Borrador;
    use crate::pagos::{Metodo, Tipo};
    use crate::pruebas::{
        INICIO, abre, adjunta, codigo, completo, crear, en_narrativa, llena, lunes, paciente,
    };
    use crate::secciones::{Contenido, Seccion};
    use crate::tareas::Tarea;

    #[test]
    fn la_ficha_se_guarda_limpia_o_dice_que_campo_esta_mal() {
        let p = Paciente {
            nombres: " Zoé ".into(),
            email: " Zoe@Ejemplo.MX ".into(),
            pais: mx::Ficha { curp: " gode561231hdfrrn00".into() },
            ..completo()
        };
        let limpio = p.limpio().unwrap();
        assert_eq!((limpio.nombres.as_str(), limpio.email.as_str()), ("Zoé", "zoe@ejemplo.mx"));
        assert_eq!(limpio.pais.clave(), "GODE561231HDFRRN00");
        type Cambio = fn(&mut Paciente);
        let casos: [(Cambio, &str); 10] = [
            (|p| p.nombres = "  ".into(), "paciente_nombre"),
            (|p| p.apellidos = String::new(), "paciente_nombre"),
            (|p| p.pais.curp = "GODE561231HDFRRN01".into(), "curp_digito"),
            (|p| p.fecha_nacimiento = Some(date(90, 12, 24)), "fecha"),
            (|p| p.email = "sin-arroba".into(), "correo"),
            (|p| p.email = "@ejemplo.mx".into(), "correo"),
            (|p| p.email = "dos@veces@ejemplo.mx".into(), "correo"),
            (|p| p.email = "zoe@ejemplo".into(), "correo"),
            (|p| p.email = "zoe sola@ejemplo.mx".into(), "correo"),
            (|p| p.liga = "http://ejemplo.mx".into(), "liga"),
        ];
        for (cambio, esperado) in casos {
            let mut malo = completo();
            cambio(&mut malo);
            assert_eq!(codigo(malo.limpio()), esperado);
        }
        let minimo = Paciente { nombres: "Zoé".into(), apellidos: "Peña".into(), ..Paciente::default() };
        assert!(minimo.limpio().is_ok());
    }

    #[test]
    fn el_sobre_lleva_los_nombres_de_monali_y_abre_los_de_antes() {
        let json = serde_json::to_value(completo().limpio().unwrap()).unwrap();
        let esperado = serde_json::json!({
            "nombres": "Zoraida", "apellidos": "Ñúñez Prueba", "fecha_nacimiento": "1956-12-31", "sexo": "F",
            "telefono": "55 1234 5678", "email": "zoraida@ejemplo.mx", "domicilio": "Calle Inventada 7",
            "liga": "https://ejemplo.mx/sala-zoraida", "pais": { "curp": "GODE561231HDFRRN00" },
        });
        assert_eq!(json, esperado);
        let vieja = r#"{"nombres":"Zoé","apellidos":"Peña","telefono":"55"}"#;
        assert_eq!(serde_json::from_str::<Paciente>(vieja).unwrap().nombre(), "Zoé Peña");
    }

    #[test]
    fn se_busca_por_nombre_telefono_o_curp_sin_acentos() {
        let p = completo();
        for si in [
            "",
            "zoraida n",
            "NUÑEZ",
            "nunez",
            " prueba ",
            "5678",
            "1234-56",
            "55123",
            "gode5612",
            "@ejemplo",
        ] {
            assert!(p.coincide(si), "{si}");
        }
        for no in ["zoe", "nunez zoraida", "9999", "calle", "-"] {
            assert!(!p.coincide(no), "{no}");
        }
    }

    #[test]
    fn avisa_de_un_posible_duplicado_y_lo_crea_si_se_insiste() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let Alta::Hecha(p) = b.dar_de_alta(&completo(), false).unwrap() else { panic!("no hay nadie más") };
        b.archivar(&p.uid, true).unwrap();
        let parecidos = |cambio: fn(&mut Paciente)| {
            let mut otro = Paciente { uid: crate::llaves::uid(), pais: mx::Ficha::default(), ..completo() };
            cambio(&mut otro);
            match b.dar_de_alta(&otro, false).unwrap() {
                Alta::Parecidos(v) => v.len(),
                Alta::Hecha(nuevo) => {
                    // Para que el siguiente caso solo se compare con el primero.
                    b.bloquear_paciente(&nuevo.uid, "").unwrap();
                    0
                }
            }
        };
        assert_eq!(parecidos(|_| ()), 1, "aunque esté archivado");
        assert_eq!(parecidos(|p| p.nombres = "  zoraidá ".into()), 1);
        assert_eq!(parecidos(|p| p.apellidos = "NUÑEZ   prueba".into()), 1);
        assert_eq!(parecidos(|p| p.fecha_nacimiento = None), 1);
        assert_eq!(parecidos(|p| p.fecha_nacimiento = Some(date(1990, 1, 1))), 0, "nacieron en otra fecha");
        assert_eq!(parecidos(|p| p.nombres = "Zoé".into()), 0);
        let misma_curp = |p: &mut Paciente| {
            (p.nombres, p.fecha_nacimiento) = ("Otra".into(), None);
            p.pais = completo().pais;
        };
        assert_eq!(parecidos(misma_curp), 1);
        let otro = Paciente { uid: crate::llaves::uid(), ..completo() };
        assert!(matches!(b.dar_de_alta(&otro, true).unwrap(), Alta::Hecha(_)));
        assert_eq!(b.pacientes().unwrap().len(), 2);
        let ultimos = b.eventos(&Default::default(), 2).unwrap();
        assert_eq!((ultimos[0].accion.as_str(), ultimos[0].objeto.as_str()), ("pacientes.alta", &*otro.uid));
        assert_eq!(ultimos[1].datos, r#"{"coincidencias":1}"#);
    }

    #[test]
    fn archivar_se_deshace_y_mientras_tanto_no_se_edita() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        assert!(p.alta > 0 && p.archivado.is_none());
        b.archivar(&p.uid, true).unwrap();
        assert!(b.pacientes().unwrap()[0].archivado.is_some());
        assert_eq!(codigo(b.guardar_paciente(&p)), "archivado");
        b.archivar(&p.uid, false).unwrap();
        assert_eq!(b.guardar_paciente(&p).unwrap(), p);
        assert_eq!(b.pacientes().unwrap(), [p]);
        assert_eq!(codigo(b.archivar("nadie", true)), "no_esta");
    }

    #[test]
    fn un_bloqueado_no_sale_en_ningun_lado_ni_vuelve() {
        let dir = tempfile::tempdir().unwrap();
        let (b, p) = llena(dir.path());
        let otro = b.guardar_paciente(&paciente()).unwrap();
        let suyo = b.ver_paciente(&p.uid).unwrap()[0].uid.clone();
        let familia = b.nuevo_expediente(&[&p.uid, &otro.uid]).unwrap();
        let solo_del_otro = b.nuevo_expediente(&[&otro.uid]).unwrap();
        // En cada uno: una nota firmada con alerta y anexo, un borrador, y una sección a medias.
        let campos = serde_json::json!({ "nota": "x", "riesgo_suicida": true });
        let a_medias = Contenido { texto: "x".into(), ..Default::default() };
        let notas = [&suyo, &familia].map(|e| {
            let nota = en_narrativa(&b, e, &campos);
            let firmada = b.firmar_nota(&nota).unwrap();
            b.anexar(&firmada, "x").unwrap();
            b.guardar_borrador(e, Seccion::Historia, &a_medias).unwrap();
            [firmada, b.guardar_nota(&nota).unwrap()]
        });
        // Y adjuntos en cada lugar, uno ya abierto, y una tarea.
        let suyas = |e: &str| {
            let descripcion = Some("x".into());
            Tarea { expediente: e.into(), descripcion, ..Default::default() }
        };
        let adjuntos = [&suyo, &familia].into_iter().zip(&notas).map(|(e, [firmada, borrador])| {
            b.guardar_tarea(&suyas(e)).unwrap();
            [Destino::Expediente(e), Destino::Nota(borrador), Destino::Anexo(firmada)]
                .map(|destino| adjunta(&b, destino, "x.pdf", "x").unwrap())
        });
        let adjuntos: Vec<_> = adjuntos.collect();
        assert!(b.ver_paciente(&otro.uid).unwrap().iter().any(|e| e.alerta));
        let cita = b.citas(INICIO, INICIO + 1).unwrap().remove(0);
        b.agregar_excepcion(lunes(0, 0, 0), lunes(9, 0, 0), true).unwrap();
        let pedido = |inicio| Pedido {
            paciente: &p.uid,
            tipo: &cita.tipo,
            sala: None,
            inicio,
            estado: Estado::Solicitada,
        };
        let serie = b.agendar_serie(&pedido(lunes(0, 10, 0)), Cada::Semana, 2).unwrap();
        // Lo que pagó no se le cobra a nadie más, y su número de recibo no se vuelve a usar.
        let pago = b.cobrar(&cita.uid, 100, Tipo::Pago, Metodo::Efectivo).unwrap();
        let hecha = Pedido { estado: Estado::Completada, ..pedido(lunes(2, 10, 0)) };
        b.agendar(&hecha).unwrap();
        let todo = || b.finanzas(date(1990, 1, 1), date(2199, 1, 1)).unwrap();
        assert!(todo().cobrado == 100 && todo().pendiente > 0);
        b.bloquear_paciente(&p.uid, " Pidió cancelar sus datos ").unwrap();

        let revisar = |b: &Boveda| {
            assert_eq!(b.pacientes().unwrap(), std::slice::from_ref(&otro));
            assert!(b.citas(0, i64::MAX).unwrap().is_empty());
            let quedan = b.ver_paciente(&otro.uid).unwrap();
            assert_eq!(quedan.iter().map(|e| &e.uid).collect::<Vec<_>>(), [&solo_del_otro]);
            assert!(!quedan[0].alerta);
            for (e, [firmada, borrador]) in [&suyo, &familia].into_iter().zip(&notas) {
                let nota = en_narrativa(b, e, &campos);
                let no_esta = [
                    codigo(b.notas(e)),
                    codigo(b.guardar_nota(&nota)),
                    codigo(b.guardar_nota(&Borrador { uid: Some(borrador), ..nota })),
                    codigo(b.guardar_nota(&Borrador {
                        uid: Some(borrador),
                        expediente: &solo_del_otro,
                        ..nota
                    })),
                    codigo(b.firmar_nota(&Borrador { uid: Some(borrador), ..nota })),
                    codigo(b.descartar_nota(borrador)),
                    codigo(b.anexar(firmada, "y")),
                    codigo(b.borrador_anexo(firmada)),
                    codigo(b.guardar_borrador_anexo(firmada, "y")),
                    codigo(b.borrador(e, Seccion::Historia)),
                    codigo(b.guardar_borrador(e, Seccion::Historia, &a_medias)),
                    codigo(b.quitar_borrador(e, Seccion::Historia)),
                ];
                assert_eq!(no_esta, ["no_esta"; 12]);
                let no_esta = [
                    codigo(b.adjuntos(e)),
                    codigo(b.tareas(e)),
                    codigo(b.guardar_tarea(&suyas(e))),
                    codigo(b.descartar_anexo(firmada)),
                    codigo(adjunta(b, Destino::Expediente(e), "y.pdf", "y")),
                    codigo(adjunta(b, Destino::Nota(borrador), "y.pdf", "y")),
                    codigo(adjunta(b, Destino::Anexo(firmada), "y.pdf", "y")),
                ];
                assert_eq!(no_esta, ["no_esta"; 7]);
            }
            for adjunto in adjuntos.iter().flatten() {
                assert_eq!(codigo(b.abrir_adjunto(adjunto).map(drop)), "no_esta");
                assert_eq!(codigo(b.quitar_adjunto(adjunto)), "no_esta");
            }
            assert!(b.adjuntos(&solo_del_otro).unwrap().is_empty());
            assert!(b.tareas(&solo_del_otro).unwrap().is_empty());
            let libre = lunes(1, 10, 0);
            let no_esta = [
                codigo(b.ver_paciente(&p.uid)),
                codigo(b.guardar_paciente(&p)),
                codigo(b.archivar(&p.uid, false)),
                codigo(b.bloquear_paciente(&p.uid, "")),
                codigo(b.nuevo_expediente(&[&p.uid])),
                codigo(b.agendar(&pedido(libre))),
                codigo(b.agendar_serie(&pedido(libre), Cada::Semana, 2)),
                codigo(b.cita(&cita.uid)),
                codigo(b.marcar(&cita.uid, Estado::Cancelada)),
                codigo(b.reagendar(&cita.uid, libre, None)),
                codigo(b.cancelar_serie(&serie, 0)),
                codigo(b.ver_expediente(&suyo)),
                codigo(b.ver_expediente(&familia)),
            ];
            assert_eq!(no_esta, ["no_esta"; 13]);
            let no_esta = [
                codigo(b.cuenta(&cita.uid)),
                codigo(b.cobrar(&cita.uid, 1, Tipo::Pago, Metodo::Efectivo)),
                codigo(b.anular_pago(&pago)),
                codigo(b.recibo(&pago)),
            ];
            assert_eq!(no_esta, ["no_esta"; 4]);
            assert_eq!(b.finanzas(date(1990, 1, 1), date(2199, 1, 1)).unwrap(), Default::default());
            // Ni se parece a nadie: decirlo sería mostrarlo.
            let igual = Paciente { uid: crate::llaves::uid(), apellidos: "Única".into(), ..p.clone() };
            assert!(matches!(b.dar_de_alta(&igual, false).unwrap(), Alta::Hecha(_)));
            b.bloquear_paciente(&igual.uid, "").unwrap();
        };
        revisar(&b);
        // Tampoco con SQL directo: ni a la persona, ni sacándola de sus expedientes.
        b.con.execute_batch("PRAGMA foreign_keys=OFF").unwrap();
        let (el, otra) = (&p.uid, &otro.uid);
        for sql in [
            "UPDATE paciente SET bloqueado = NULL",
            "DELETE FROM paciente WHERE bloqueado IS NOT NULL",
            "INSERT OR REPLACE INTO paciente SELECT uid, sobre, alta, NULL, NULL, NULL FROM paciente",
            &format!("UPDATE OR REPLACE paciente SET uid = '{el}' WHERE uid = '{otra}'"),
            &format!("DELETE FROM integrante WHERE paciente = '{el}'"),
            &format!("UPDATE integrante SET expediente = 'x' WHERE paciente = '{el}'"),
            &format!("UPDATE OR REPLACE integrante SET paciente = '{otra}' WHERE paciente = '{el}'"),
            "INSERT OR REPLACE INTO integrante SELECT expediente, paciente FROM integrante",
            &format!("REPLACE INTO integrante VALUES ('{familia}', '{otra}')"),
            &format!("INSERT INTO integrante VALUES ('{solo_del_otro}', 'nadie')"),
            "UPDATE expediente SET uid = 'x' || uid",
            &format!("UPDATE OR REPLACE expediente SET uid = '{familia}' WHERE uid = '{solo_del_otro}'"),
            "DELETE FROM expediente",
            "INSERT OR REPLACE INTO expediente SELECT uid, 0 FROM expediente",
            &format!("UPDATE nota SET expediente = '{solo_del_otro}'"),
            &format!("UPDATE adjunto SET expediente = '{solo_del_otro}'"),
            &format!("UPDATE tarea SET expediente = '{solo_del_otro}'"),
            &format!("UPDATE cita SET paciente = '{otra}'"),
            &format!(
                "REPLACE INTO cita SELECT uid, '{otra}', tipo, sala, serie, inicio, fin, estado, precio FROM cita"
            ),
            "DELETE FROM pago",
            "UPDATE pago SET cita = 'x'",
        ] {
            let error = b.con.execute(sql, []).err().and_then(|e| e.sqlite_extended_error_code());
            assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
            assert_eq!(codigo(b.ver_expediente(&familia)), "no_esta", "{sql}");
        }
        for tabla in ["paciente", "integrante", "expediente"] {
            let rowid = b.con.prepare(&format!("SELECT rowid FROM {tabla}"));
            assert!(rowid.is_err(), "{tabla}: sin otra forma de reemplazar una fila");
        }
        drop(b);
        let b = abre(dir.path(), crate::pruebas::CLAVE).unwrap();
        revisar(&b);
        let suya = Pedido { paciente: &otro.uid, ..pedido(lunes(3, 10, 0)) };
        let suya = b.agendar(&suya).unwrap();
        b.cobrar(&suya, 1, Tipo::Pago, Metodo::Efectivo).unwrap();
        assert_eq!(b.cuenta(&suya).unwrap().pagos[0].numero, 2);
    }

    #[test]
    fn cinco_mil_pacientes_se_abren_y_se_buscan_en_menos_de_un_segundo() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        crate::ejemplo::cargar(&b, 5000).unwrap();
        let antes = std::time::Instant::now();
        let todos = b.pacientes().unwrap();
        let abrir = antes.elapsed();
        let antes = std::time::Instant::now();
        let hallados = todos.iter().filter(|p| p.coincide("zoe ejemplo")).count();
        let buscar = antes.elapsed();
        println!("5,000 pacientes: abrir {abrir:?}, buscar {buscar:?} ({hallados} hallados)");
        assert!(todos.len() == 5000 && hallados > 0);
        assert!((abrir + buscar).as_millis() < 1000, "{abrir:?} {buscar:?}");
    }
}
