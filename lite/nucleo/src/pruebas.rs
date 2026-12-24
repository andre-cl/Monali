//! Lo que comparten las pruebas: los vectores de `spec/`, sus formatos y una bóveda sintética.

use std::cell::{Cell, RefCell};
use std::fs::{File, TryLockError};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use base64::prelude::*;
use jiff::ToSpan;
use jiff::civil::{Date, DateTime, date, time};
use serde_json::{Value, json};

use crate::Resultado;
use crate::adjuntos::{Adjunto, Destino};
use crate::base::{Boveda, Entrada};
use crate::bitacora::Accion;
use crate::cie::Catalogo;
use crate::citas::{self, Cada, Pedido};
use crate::esquema::MIGRACIONES;
use crate::finanzas::{Categoria, Gasto};
use crate::horario::{Horario, Regla};
use crate::llaves::{self, Costo};
use crate::notas::{Borrador, Firma};
use crate::pacientes::Paciente;
use crate::pagos::{self, Metodo};
use crate::pais::mx;
use crate::perfil::Perfil;
use crate::plantilla::Plantilla;
use crate::secciones::{Contenido, Seccion};
use crate::servicios::{Consultorio, Modalidad, Sala, Tipo, contexto};
use crate::tareas::{Estado, Tarea};
use crate::testigo::{Apunte, Testigo};

pub const CLAVE: &str = "girasol tranvía cuaderno lluvia 41";
pub const OTRA: &str = "77 pingüinos leen bajo un alero";
pub const KIT: [u8; 32] = [7; 32];
pub const BARATO: Costo = Costo { ops: 1, mem: 8192 };
pub const NOTA: &str = "Duró **50** minutos: pingüino, acción, 😀. Refiere insomnio";
/// El texto de cada sección de `con_todo`, en el orden de `Seccion::TODAS`.
pub const SECCIONES: [&str; 5] = [
    "Creció en Tepoztlán con su abuela",
    "Descartar hipotiroidismo",
    "Sertralina 50 mg",
    "Eulalia Contacto, 55 8765 4321",
    "Preguntar por la mudanza",
];
/// Un horario que no se confunde con otra cosa al buscarlo en un archivo.
pub const INICIO: i64 = 0x6a5b_4c3d;

type Gancho = Box<dyn FnMut(&'static str) -> Resultado<()>>;

thread_local! {
    static GANCHO: RefCell<Option<Gancho>> = const { RefCell::new(None) };
}

/// Lo que llama el programa en cada paso donde un corte importa.
pub fn paso(nombre: &'static str) -> Resultado<()> {
    // Se quita mientras corre: el gancho también usa el programa.
    let Some(mut gancho) = GANCHO.take() else { return Ok(()) };
    let sigue = gancho(nombre);
    GANCHO.set(Some(gancho));
    sigue
}

/// Corre `trabajo` con un gancho en cada paso.
pub fn en_cada_paso<T>(
    gancho: impl FnMut(&'static str) -> Resultado<()> + 'static,
    trabajo: impl FnOnce() -> T,
) -> T {
    GANCHO.set(Some(Box::new(gancho)));
    let valor = trabajo();
    GANCHO.set(None);
    valor
}

pub fn perfil() -> Perfil {
    Perfil {
        nombre: "Mariana Sintética".into(),
        cedula: "7654321".into(),
        consultorio: "Consultorio Jacaranda".into(),
        zona: "America/Mexico_City".into(),
    }
}

pub fn paciente() -> Paciente {
    Paciente {
        uid: llaves::uid(),
        nombres: "Zoraida".into(),
        apellidos: "Ñúñez Prueba".into(),
        telefono: "5512345678".into(),
        ..Paciente::default()
    }
}

/// Con todos los campos.
pub fn completo() -> Paciente {
    Paciente {
        fecha_nacimiento: Some(date(1956, 12, 31)),
        sexo: "F".into(),
        telefono: "55 1234 5678".into(),
        email: "zoraida@ejemplo.mx".into(),
        domicilio: "Calle Inventada 7".into(),
        liga: "https://ejemplo.mx/sala-zoraida".into(),
        pais: mx::Ficha { curp: "GODE561231HDFRRN00".into() },
        ..paciente()
    }
}

pub fn codigo<T>(r: Resultado<T>) -> &'static str {
    r.err().map_or("", |e| e.codigo())
}

pub fn crear(dir: &Path) -> Resultado<Boveda> {
    Boveda::crear_con(dir, CLAVE, &KIT, &perfil(), &mudo(), BARATO, MIGRACIONES)
}

/// Una bóveda con un paciente, su expediente con una nota, y una cita.
pub fn llena(dir: &Path) -> (Boveda, Paciente) {
    let b = crear(dir).unwrap();
    let p = b.guardar_paciente(&paciente()).unwrap();
    let expediente = b.nuevo_expediente(&[&p.uid]).unwrap();
    b.guardar_nota(&en_narrativa(&b, &expediente, &json!({ "nota": NOTA }))).unwrap();
    cita_directa(&b, &p.uid);
    (b, p)
}

fn tipo(nombre: &str, precio: i64, modalidad: Modalidad) -> Tipo {
    let (nombre, color) = (nombre.into(), "#3366AA".into());
    Tipo {
        uid: String::new(),
        nombre,
        duracion: 50,
        precio,
        color,
        modalidad,
        prueba: String::new(),
        activo: true,
    }
}

/// Una cita en `INICIO`, sin dar de alta un consultorio ni un horario.
fn cita_directa(b: &Boveda, paciente: &str) {
    let (uid, de) = (llaves::uid(), llaves::uid());
    let sobre =
        b.cifrar_json(&tipo("Consulta caleidoscópica", 80_000, Modalidad::Ambas), &contexto("tipo", &de));
    b.juntos(|| {
        b.con.execute("INSERT INTO tipo VALUES (?, ?)", rusqlite::params![de, sobre?])?;
        b.con.execute(
            "INSERT INTO cita VALUES (?, ?, ?, NULL, NULL, ?, ?, 'solicitada', NULL)",
            rusqlite::params![uid, paciente, de, INICIO, INICIO + 3000],
        )?;
        b.registrar(Accion::CitaAlta, &uid, &[])
    })
    .unwrap();
}

/// La agenda de `backend/tests/scheduling/conftest.py`: tres salas, abierta todos los días de 8 a 20 (también los
/// festivos), un tipo presencial y otro en línea de 50 minutos, y un paciente.
pub struct Agenda {
    pub b: Boveda,
    pub salas: [String; 3],
    pub presencial: String,
    pub en_linea: String,
    pub paciente: String,
}

pub fn agenda(dir: &Path) -> Agenda {
    let b = crear(dir).unwrap();
    let centro = Consultorio { nombre: "Centro".into(), ..Default::default() };
    let centro = b.guardar_consultorio(&centro).unwrap();
    let salas = [0, 1, 2].map(|i| {
        b.guardar_sala(&centro, &Sala { nombre: format!("Sala {i}"), ..Default::default() }).unwrap()
    });
    let reglas = (0..7).map(|dia| Regla { dia, desde: time(8, 0, 0, 0), hasta: time(20, 0, 0, 0) }).collect();
    b.guardar_horario(&Horario { reglas, descanso: 0, festivos: true }).unwrap();
    let presencial = b.guardar_tipo(&tipo("Sesión", 80_000, Modalidad::Presencial)).unwrap();
    let en_linea = b.guardar_tipo(&tipo("En línea", 70_000, Modalidad::EnLinea)).unwrap();
    let paciente = b.guardar_paciente(&paciente()).unwrap().uid;
    Agenda { b, salas, presencial, en_linea, paciente }
}

impl Agenda {
    pub fn pedido(&self, inicio: DateTime) -> Pedido<'_> {
        let (paciente, tipo, sala) = (&self.paciente, &self.presencial, Some(&*self.salas[0]));
        Pedido { paciente, tipo, sala, inicio, estado: citas::Estado::Solicitada }
    }

    /// Agenda a esa hora y dice con qué chocó, o nada.
    pub fn choque(&self, inicio: DateTime) -> &'static str {
        codigo(self.b.agendar(&self.pedido(inicio)))
    }

    /// Un candado de la base rechaza este SQL.
    pub fn negado(&self, sql: &str) {
        let error = self.b.con.execute(sql, []).err().and_then(|e| e.sqlite_extended_error_code());
        assert_eq!(error, Some(rusqlite::ffi::SQLITE_CONSTRAINT_TRIGGER), "{sql}");
    }

    pub fn cambiar_tipo(&self, cambio: fn(&mut Tipo)) {
        let mut tipo = self.b.tipos().unwrap().into_iter().find(|t| t.uid == self.presencial).unwrap();
        cambio(&mut tipo);
        self.b.guardar_tipo(&tipo).unwrap();
    }
}

/// Hora local de la semana del lunes 2 de noviembre de 2026; `dia` 0 es el lunes.
pub fn lunes(dia: i64, hora: i8, minuto: i8) -> DateTime {
    (date(2026, 11, 2) + dia.days()).at(hora, minuto, 0, 0)
}

/// Una plantilla propia con un campo de cada tipo, casi todos con alerta.
pub fn propia() -> Plantilla {
    let opciones = json!([{ "valor": "calma", "etiqueta": "Serenísima" }, { "valor": "crisis", "etiqueta": "Zafarrancho" }]);
    serde_json::from_value(json!({ "clave": "", "nombre": "Bitácora onírica", "campos": [
        { "id": "relato", "tipo": "texto_enriquecido", "etiqueta": "Relato nocturno", "obligatorio": true },
        { "id": "titulo", "tipo": "texto_corto", "etiqueta": "Título breve", "ayuda": "Sin nombres propios" },
        { "id": "animo", "tipo": "escala", "etiqueta": "Ánimo", "min": 0, "max": 10, "alerta": { "a_lo_mas": 2 } },
        { "id": "riesgo", "tipo": "si_no", "etiqueta": "Riesgo", "alerta": { "igual": true } },
        { "id": "clima", "tipo": "seleccion", "etiqueta": "Clima", "opciones": opciones, "alerta": { "igual": "crisis" } },
        { "id": "cuando", "tipo": "fecha", "etiqueta": "Cuándo" },
        { "id": "horas", "tipo": "numero", "etiqueta": "Horas", "alerta": { "a_lo_mas": 4.5 } },
    ]}))
    .unwrap()
}

/// Agrega un PDF sintético que se llama y dice esto.
pub fn adjunta(b: &Boveda, destino: Destino<'_>, nombre: &str, dice: &str) -> Resultado<String> {
    let dir = tempfile::tempdir().unwrap();
    let ruta = dir.path().join(nombre);
    std::fs::write(&ruta, format!("%PDF-1.7 {dice}")).unwrap();
    b.adjuntar(destino, &ruta)
}

/// Los adjuntos de `con_todo`, por nombre, y lo que dicen. El segundo está archivado.
const ADJUNTOS: [(&str, &str); 7] = [
    ("Electroencefalograma.pdf", "Ondas parsimoniosas"),
    ("Radiografía.pdf", "Escoliosis leve"),
    ("Genograma.pdf", "Tres generaciones de relojeros"),
    ("Polisomnografía.pdf", "Apnea intermitente"),
    ("Autorretrato.pdf", "Lápiz sobre papel de estraza"),
    ("Carta escolar.pdf", "Ausencias frecuentes"),
    ("Constancia laboral.pdf", "Turno nocturno"),
];
const TAREAS: [(&str, Option<jiff::civil::Date>, Estado); 3] = [
    ("Registro de sueño quincenal", Some(date(2026, 1, 31)), Estado::Pendiente),
    ("Respiración diafragmática", None, Estado::Hecha),
    ("Caminata vespertina", None, Estado::Cancelada),
];

/// A `llena` le agrega algo de cada cosa que se guarda: las secciones con dos versiones y una a medias, una
/// plantilla propia con dos versiones, una nota firmada con ella y con un anexo, adjuntos en cada lugar donde
/// caben, tareas, un expediente de familia, alguien archivado, alguien bloqueado y la CIE-10. Devuelve el
/// expediente individual.
pub fn con_todo(b: &Boveda, p: &Paciente) -> String {
    b.guardar_paciente(&Paciente { uid: p.uid.clone(), ..completo() }).unwrap();
    let expediente = b.ver_paciente(&p.uid).unwrap().remove(0).uid;
    let ansiedad: Vec<_> = Catalogo::cie11().buscar("6B00", 1).into_iter().cloned().collect();
    for (s, texto) in Seccion::TODAS.into_iter().zip(SECCIONES) {
        let diagnosticos = if s == Seccion::Diagnosticos { ansiedad.clone() } else { vec![] };
        b.guardar_seccion(
            &expediente,
            s,
            &Contenido { texto: "borrador huidizo".into(), ..Default::default() },
        )
        .unwrap();
        b.guardar_seccion(&expediente, s, &Contenido { texto: texto.into(), diagnosticos }).unwrap();
    }
    let a_medias = Contenido { texto: "Trastabillando entre sueños".into(), ..Default::default() };
    b.guardar_borrador(&expediente, Seccion::Historia, &a_medias).unwrap();
    let mut plantilla = propia();
    let primera = b.guardar_plantilla(None, plantilla.clone()).unwrap();
    plantilla.nombre = "Bitácora onírica renovada".into();
    b.guardar_plantilla(Some(&primera.uid), plantilla).unwrap();
    let campos = json!({
        "relato": "Voló sobre un **archipiélago**", "titulo": "Vuelo", "animo": 2, "riesgo": true,
        "clima": "crisis", "cuando": "2026-02-28", "horas": 4.5,
    });
    let [suelto, archivado, de_borrador, uno, dos, de_anexo, por_anexar] = ADJUNTOS;
    let mas = |destino: Destino<'_>, (nombre, dice): (&str, &str)| adjunta(b, destino, nombre, dice).unwrap();
    mas(Destino::Expediente(&expediente), suelto);
    let archivado = mas(Destino::Expediente(&expediente), archivado);
    b.quitar_adjunto(&archivado).unwrap();
    mas(Destino::Nota(&b.notas(&expediente).unwrap()[0].uid), de_borrador);
    let nota = Borrador {
        uid: None,
        expediente: &expediente,
        plantilla: &primera.uid,
        version: 1,
        campos: campos.as_object().unwrap(),
    };
    let uid = b.guardar_nota(&nota).unwrap();
    mas(Destino::Nota(&uid), uno);
    mas(Destino::Nota(&uid), dos);
    let firmada = b.firmar_nota(&Borrador { uid: Some(&uid), ..nota }).unwrap();
    mas(Destino::Anexo(&firmada), de_anexo);
    b.anexar(&firmada, "Olvidó mencionar el crepúsculo").unwrap();
    mas(Destino::Anexo(&firmada), por_anexar);
    for (descripcion, fecha_limite, estado) in TAREAS {
        let (uid, descripcion) = (String::new(), Some(descripcion.to_owned()));
        let expediente = expediente.clone();
        b.guardar_tarea(&Tarea { uid, expediente, descripcion, fecha_limite, estado }).unwrap();
    }
    b.guardar_borrador_anexo(&firmada, "Vislumbra otro anexo").unwrap();
    agenda_completa(b, &p.uid).unwrap();
    let otro = |nombres: &str| {
        let p = Paciente { nombres: nombres.into(), apellidos: "Quetzalli".into(), ..paciente() };
        b.guardar_paciente(&p).unwrap()
    };
    let (archivado, bloqueado) = (otro("Teodomira"), otro("Hermenegildo"));
    b.nuevo_expediente(&[&p.uid, &archivado.uid]).unwrap();
    b.archivar(&archivado.uid, true).unwrap();
    b.bloquear_paciente(&bloqueado.uid, "Carta notariada").unwrap();
    b.importar_cie10("clave,descripcion\nF41.1,Zozobra sintética\n".as_bytes()).unwrap();
    expediente
}

/// Lo de la agenda: un consultorio con su sala, un tipo, el horario, un día libre, una cita en cada estado y una serie.
/// Y lo del dinero: tres pagos, el segundo anulado, y dos gastos.
pub fn agenda_completa(b: &Boveda, paciente: &str) -> Resultado<()> {
    let (nombre, direccion) = ("Torre Bugambilia".into(), "Privada Colibrí 12".into());
    let consultorio = b.guardar_consultorio(&Consultorio { nombre, direccion, ..Default::default() })?;
    let sala =
        b.guardar_sala(&consultorio, &Sala { nombre: "Sala Obsidiana".into(), ..Default::default() })?;
    let nuevo = Tipo { prueba: "phq9".into(), ..tipo("Tamizaje vespertino", 123_456, Modalidad::Presencial) };
    let de = b.guardar_tipo(&nuevo)?;
    let reglas = (0..7).map(|dia| Regla { dia, desde: time(8, 7, 0, 0), hasta: time(20, 3, 0, 0) }).collect();
    b.guardar_horario(&Horario { reglas, descanso: 5, festivos: false })?;
    b.agregar_excepcion(lunes(5, 0, 0), lunes(6, 0, 0), false)?;
    let pedido =
        |inicio| Pedido { paciente, tipo: &de, sala: Some(&sala), inicio, estado: Default::default() };
    for (hora, estado) in (9..).step_by(2).zip(citas::Estado::TODOS) {
        let cita = b.agendar(&Pedido { estado, ..pedido(lunes(0, hora, 0)) })?;
        if estado == citas::Estado::Completada {
            b.cobrar(&cita, 45_600, pagos::Tipo::Anticipo, Metodo::Transferencia)?;
            let equivocado = b.cobrar(&cita, 77_700, pagos::Tipo::Pago, Metodo::Tarjeta)?;
            b.anular_pago(&equivocado)?;
            b.cobrar(&cita, 77_800, pagos::Tipo::Pago, Metodo::Efectivo)?;
        }
    }
    b.agendar_serie(&pedido(lunes(1, 10, 0)), Cada::Quincena, 3)?;
    GASTOS.into_iter().try_for_each(|g| b.guardar_gasto(&gasto(g)).map(drop))
}

/// Concepto, categoría, monto, fecha, y hasta cuándo se repite.
type UnGasto = (&'static str, Categoria, i64, Date, Option<Date>);
const GASTOS: [UnGasto; 2] = [
    (
        "Asesoría contable de Policarpo",
        Categoria::Honorarios,
        234_500,
        date(2026, 10, 31),
        Some(date(2027, 3, 31)),
    ),
    ("Fumigación del jardín", Categoria::Servicios, 98_700, date(2026, 11, 4), None),
];

fn gasto((concepto, categoria, monto, fecha, hasta): UnGasto) -> Gasto {
    let (uid, concepto, mensual) = (String::new(), concepto.into(), hasta.is_some());
    Gasto { uid, concepto, categoria, monto, fecha, mensual, hasta }
}

/// Lo que dejó `agenda_completa`.
pub fn revisar_agenda(b: &Boveda) {
    let tipo = b.tipos().unwrap().into_iter().find(|t| t.nombre == "Tamizaje vespertino").unwrap();
    assert_eq!((tipo.precio, tipo.prueba.as_str()), (123_456, "phq9"));
    let consultorio = b.consultorios().unwrap().remove(0);
    let nombres = [&consultorio.nombre, &consultorio.direccion, &consultorio.salas[0].nombre];
    assert_eq!(nombres, ["Torre Bugambilia", "Privada Colibrí 12", "Sala Obsidiana"]);
    let horario = b.horario().unwrap();
    assert_eq!((horario.reglas.len(), horario.descanso, horario.festivos), (7, 5, false));
    assert_eq!(b.excepciones_entre(0, i64::MAX).unwrap().len(), 1);
    let citas: Vec<_> = b.citas(INICIO + 1, i64::MAX).unwrap();
    assert!(citas.iter().all(|c| c.tipo == tipo.uid && c.sala.as_ref() == Some(&consultorio.salas[0].uid)));
    let estados: Vec<_> = citas.iter().take(5).map(|c| (c.estado, c.precio)).collect();
    let esperados = citas::Estado::TODOS.map(|e| (e, (e == citas::Estado::Completada).then_some(123_456)));
    assert_eq!(estados, esperados);
    assert!(citas.len() == 8 && citas[5].serie.is_some() && citas[5].serie == citas[7].serie);
    let cuenta = b.cuenta(&citas[4].uid).unwrap();
    let pagos: Vec<_> = cuenta.pagos.iter().map(|p| (p.numero, p.monto, p.anulado.is_some())).collect();
    assert_eq!(pagos, [(1, 45_600, false), (2, 77_700, true), (3, 77_800, false)]);
    assert_eq!(cuenta.saldo(), 56);
    let (desde, hasta) = (date(2026, 11, 1), date(2026, 12, 1));
    let gastos: Vec<_> = b.gastos(desde, hasta).unwrap();
    let gastos: Vec<_> = gastos.into_iter().map(|g| Gasto { uid: String::new(), ..g }).collect();
    assert_eq!(gastos, GASTOS.map(gasto));
    let resumen = b.finanzas(desde, hasta).unwrap();
    assert_eq!((resumen.pendiente, resumen.gastos), (56, 234_500 + 98_700));
}

/// Escribe el borrador de un expediente, en la plantilla narrativa. Si ya había una nota, la reescribe.
pub fn escribir_nota(b: &Boveda, expediente: &str, texto: &str) -> Resultado<String> {
    let campos = json!({ "nota": texto });
    let nota = b.notas(expediente)?.into_iter().next();
    b.guardar_nota(&Borrador { uid: nota.as_ref().map(|n| &*n.uid), ..en_narrativa(b, expediente, &campos) })
}

/// Una nota nueva con estos campos de la narrativa.
pub fn en_narrativa<'a>(b: &Boveda, expediente: &'a str, campos: &'a Value) -> Borrador<'a> {
    let narrativa = b.plantillas().unwrap().into_iter().find(|v| v.plantilla.clave == "narrativa").unwrap();
    let campos = campos.as_object().unwrap();
    Borrador { uid: None, expediente, plantilla: narrativa.uid.leak(), version: narrativa.numero, campos }
}

/// Lo que dice la nota narrativa de un expediente; vacío, si no tiene.
pub fn texto_de(b: &Boveda, expediente: &str) -> String {
    let notas = b.notas(expediente).unwrap();
    let mut campos = notas.iter().map(|n| &n.contenido.as_ref().unwrap().campos);
    campos.find_map(|c| c.get("nota")?.as_str()).unwrap_or_default().to_owned()
}

/// La nota del primer expediente de un paciente.
pub fn nota_de(b: &Boveda, paciente: &str) -> String {
    texto_de(b, &b.ver_paciente(paciente).unwrap()[0].uid)
}

/// Los nombres, ordenados.
pub fn nombres(adjuntos: &[Adjunto]) -> Vec<&str> {
    let mut nombres: Vec<_> = adjuntos.iter().map(|a| a.nombre.as_deref().unwrap_or("no abre")).collect();
    nombres.sort_unstable();
    nombres
}

/// Lo que dice un adjunto, si su firma verifica.
pub fn dice(b: &Boveda, adjunto: &str) -> Resultado<String> {
    let (abierto, dir) = (b.abrir_adjunto(adjunto)?, tempfile::tempdir().unwrap());
    let ruta = dir.path().join(&abierto.nombre);
    b.descargar(&abierto, &ruta)?;
    let texto = String::from_utf8(std::fs::read(ruta).unwrap()).unwrap();
    Ok(texto.strip_prefix("%PDF-1.7 ").unwrap().to_owned())
}

/// Lo que `con_todo` dejó de notas, plantillas, adjuntos y tareas sigue completo.
pub fn revisar_notas(b: &Boveda, expediente: &str) {
    let notas = b.notas(expediente).unwrap();
    let nota = notas.iter().find(|n| n.firmada.is_some()).unwrap();
    assert_eq!(nota.firmada.unwrap().1, Firma::Verifica);
    let contenido = nota.contenido.as_ref().unwrap();
    assert_eq!(contenido.campos["relato"], "Voló sobre un **archipiélago**");
    assert_eq!(contenido.alertas, ["animo", "riesgo", "clima", "horas"]);
    assert_eq!(nota.anexos[0].texto.as_deref(), Some("Olvidó mencionar el crepúsculo"));
    assert_eq!(b.plantilla(&nota.plantilla, nota.version).unwrap().plantilla.nombre, "Bitácora onírica");
    let ultima = b.plantillas().unwrap().pop().unwrap();
    assert_eq!((ultima.numero, ultima.plantilla.nombre.as_str()), (2, Some("Bitácora onírica renovada")));
    assert_eq!(b.borrador_anexo(&nota.uid).unwrap().as_deref(), Some("Vislumbra otro anexo"));
    let a_medias = b.borrador(expediente, Seccion::Historia).unwrap().unwrap();
    assert_eq!(a_medias.texto, "Trastabillando entre sueños");

    let adjuntos = b.adjuntos(expediente).unwrap();
    assert_eq!(adjuntos.len(), ADJUNTOS.len());
    for (nombre, texto) in ADJUNTOS {
        let a = adjuntos.iter().find(|a| a.nombre.as_deref() == Some(nombre)).unwrap();
        assert_eq!(dice(b, &a.uid).unwrap(), texto);
        assert_eq!(a.archivado.is_some(), nombre == ADJUNTOS[1].0);
    }
    let borrador = notas.iter().find(|n| n.firmada.is_none()).unwrap();
    assert_eq!(nombres(&borrador.adjuntos), ["Genograma.pdf"]);
    assert_eq!(nombres(&nota.adjuntos), ["Autorretrato.pdf", "Polisomnografía.pdf"]);
    assert_eq!(nombres(&nota.anexos[0].adjuntos), ["Carta escolar.pdf"]);
    assert_eq!(nombres(&nota.por_anexar), ["Constancia laboral.pdf"]);
    let tareas = b.tareas(expediente).unwrap();
    let tareas: Vec<_> =
        tareas.iter().map(|t| (t.descripcion.as_deref().unwrap(), t.fecha_limite, t.estado)).collect();
    assert_eq!(tareas[0], TAREAS[0]);
    assert!(tareas.len() == 3 && TAREAS.iter().all(|t| tareas.contains(t)));
}

/// Un llavero de mentira en una carpeta: ninguna prueba toca el de este equipo.
pub struct Llavero {
    dir: PathBuf,
    pub lee: Cell<bool>,
    pub escribe: Cell<bool>,
}

impl Llavero {
    pub fn en(raiz: &Path) -> Self {
        Self { dir: raiz.join("llavero"), lee: Cell::new(true), escribe: Cell::new(true) }
    }

    /// El nombre del único apunte.
    pub fn nombre(&self) -> Option<String> {
        let mut apuntes: Vec<_> = std::fs::read_dir(&self.dir).ok()?.collect();
        assert!(apuntes.len() < 2, "una entrada por cuenta");
        Some(apuntes.pop()?.unwrap().file_name().into_string().unwrap())
    }

    pub fn renglon(&self) -> Option<String> {
        std::fs::read_to_string(self.dir.join(self.nombre()?)).ok()
    }

    /// Cambia el apunte a mano, o lo borra.
    pub fn poner(&self, renglon: Option<&str>) {
        let ruta = self.dir.join(self.nombre().unwrap());
        match renglon {
            Some(renglon) => std::fs::write(ruta, renglon).unwrap(),
            None => std::fs::remove_file(ruta).unwrap(),
        }
    }
}

/// Uno que nunca contesta, para lo que no trata del testigo.
pub fn mudo() -> Llavero {
    Llavero { dir: PathBuf::new(), lee: Cell::new(false), escribe: Cell::new(false) }
}

impl Testigo for Llavero {
    fn leer(&self, nombre: &str) -> Apunte {
        match std::fs::read_to_string(self.dir.join(nombre)) {
            _ if !self.lee.get() => Apunte::NoSeSabe,
            Ok(renglon) => Apunte::Hay(renglon),
            Err(_) => Apunte::NoHay,
        }
    }

    fn escribir(&self, nombre: &str, renglon: &str) -> bool {
        if !self.escribe.get() {
            return false;
        }
        std::fs::create_dir_all(&self.dir).unwrap();
        std::fs::write(self.dir.join(nombre), renglon).is_ok()
    }
}

/// Corre `prueba` en otro proceso, con la carpeta en MONALI_PRUEBA_HIJO, hasta que llama a `listo`. Lo mata sin
/// dejarlo cerrar nada.
pub fn matar_a_medias(prueba: &str, dir: &Path) {
    let mut hijo = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", prueba])
        .env("MONALI_PRUEBA_HIJO", dir)
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let listo = dir.join("listo");
    let desde = std::time::Instant::now();
    while !listo.exists() && desde.elapsed().as_secs() < 30 && hijo.try_wait().unwrap().is_none() {
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    assert_eq!(codigo(abre(dir, CLAVE)), "en_uso", "el hijo la tiene abierta");
    hijo.kill().unwrap(); // en Linux y macOS, SIGKILL: no alcanza a cerrar nada
    hijo.wait().unwrap();
    assert!(archivos(dir).iter().any(|(n, d)| n.ends_with("-wal") && !d.is_empty()), "sin cerrar");
}

/// Otra prueba que lanza un proceso le presta por un instante los candados de esta, hasta que arranca.
pub fn insistir(mut intento: Result<(), TryLockError>, archivo: &File) -> Result<(), TryLockError> {
    for _ in 0..20 {
        if !matches!(intento, Err(TryLockError::WouldBlock)) {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(5));
        intento = archivo.try_lock();
    }
    intento
}

/// Lo último que hace el hijo de `matar_a_medias`: avisa y espera.
pub fn listo(dir: &Path) -> ! {
    std::fs::write(dir.join("listo"), "").unwrap();
    loop {
        std::thread::park();
    }
}

/// Quita los candados de la base, como haría quien edita el archivo.
pub fn sin_candados(b: &Boveda) {
    let mut consulta = b.con.prepare("SELECT name FROM sqlite_schema WHERE type = 'trigger'").unwrap();
    let nombres = consulta.query_map([], |f| f.get(0)).unwrap().collect::<Result<Vec<String>, _>>().unwrap();
    nombres.iter().for_each(|n| b.con.execute_batch(&format!("DROP TRIGGER {n}")).unwrap());
}

pub fn abre(dir: &Path, clave: &str) -> Resultado<Boveda> {
    Boveda::abrir(dir, Entrada::Clave(clave))
}

/// Todos los archivos de la carpeta, con lo que traen.
pub fn archivos(dir: &Path) -> Vec<(String, Vec<u8>)> {
    let mut out = vec![];
    for archivo in std::fs::read_dir(dir).unwrap() {
        let ruta = archivo.unwrap().path();
        let nombre = ruta.file_name().unwrap().to_string_lossy().into_owned();
        // Windows no deja leerlos mientras están bloqueados: uno va vacío y el otro es el índice del WAL.
        if cfg!(windows) && (nombre == "candado" || nombre.ends_with("-shm")) {
            continue;
        }
        out.push((nombre, std::fs::read(ruta).unwrap()));
    }
    out
}

pub fn contiene(bytes: &[u8], buscado: &[u8]) -> bool {
    memchr::memmem::find(bytes, buscado).is_some()
}

/// Ningún archivo de la carpeta trae la contraseña, el kit, el perfil, un nombre ni texto clínico.
pub fn nada_legible(dir: &Path) {
    let (kit, p, yo) = (crate::recuperacion::texto(&KIT), paciente(), perfil());
    let sin_guiones = kit.replace('-', "");
    let mut secretos: Vec<&[u8]> = vec![&KIT];
    for texto in [
        CLAVE,
        OTRA,
        &kit,
        &sin_guiones,
        &yo.nombre,
        "Mariana",
        &yo.cedula,
        &yo.consultorio,
        "Jacaranda",
        "Mexico_City",
        &p.nombres,
        &p.apellidos,
        &p.telefono,
        "insomnio",
        // Lo que agrega `con_todo`.
        "1234 5678",
        "1956-12-31",
        "zoraida@",
        "Calle Inventada",
        "sala-zoraida",
        "GODE561231",
        "Quetzalli",
        "Teodomira",
        "Hermenegildo",
        "notariada",
        "huidizo",
        "Tepoztl",
        "hipotiroidismo",
        "Sertralina",
        "Eulalia",
        "8765 4321",
        "mudanza",
        "6B00",
        "ansiedad generalizada",
        "1712535455",
        "F41.1",
        "Zozobra",
        "Trastabillando",
        "bitacora_onirica",
        "onírica",
        "Relato nocturno",
        "Sin nombres propios",
        "Zafarrancho",
        "archipi",
        "2026-02-28",
        "crepúsculo",
        "Vislumbra",
        "%PDF",
        "application/pdf",
        "encefalograma",
        "parsimoniosas",
        "Radiograf",
        "Escoliosis",
        "Genograma",
        "relojeros",
        "Polisomnogr",
        "Apnea",
        "Autorretrato",
        "estraza",
        "Carta escolar",
        "Ausencias",
        "Constancia laboral",
        "Turno nocturno",
        "quincenal",
        "diafragm",
        "vespertina",
        "caleidosc",
        "Bugambilia",
        "Colibr",
        "Obsidiana",
        "Tamizaje",
        "vespertino",
        "123456",
        "phq9",
        "#3366AA",
        "08:07",
        "\"descanso\"",
        "contable",
        "Policarpo",
        "Fumigaci",
        "honorarios",
        "concepto",
        "categoria",
    ] {
        secretos.push(texto.as_bytes());
    }
    for (nombre, bytes) in archivos(dir) {
        for secreto in &secretos {
            assert!(!contiene(&bytes, secreto), "{nombre}: {}", String::from_utf8_lossy(secreto));
        }
    }
}

pub fn cripto() -> Value {
    serde_json::from_str(include_str!("../../../spec/crypto-vectors.json")).unwrap()
}

pub fn expediente() -> Value {
    serde_json::from_str(include_str!("../../../spec/record-client-vectors.json")).unwrap()
}

pub fn texto(v: &Value) -> &str {
    v.as_str().unwrap()
}

pub fn hex(v: &Value) -> Vec<u8> {
    let s = texto(v);
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
}

pub fn b64(v: &Value) -> Vec<u8> {
    BASE64_URL_SAFE_NO_PAD.decode(texto(v)).unwrap()
}

pub fn fija<const N: usize>(v: &Value) -> [u8; N] {
    hex(v).try_into().unwrap()
}

pub fn lista(v: &Value) -> &Vec<Value> {
    let l = v.as_array().unwrap();
    assert!(!l.is_empty());
    l
}

/// Falla si `v` trae algo que ninguna prueba de Rust mira: hay que cubrirlo y agregarlo aquí.
fn solo(v: &Value, conocidas: &str) {
    let mut esperadas: Vec<_> = conocidas.split(' ').collect();
    esperadas.sort_unstable();
    let mut claves: Vec<_> = v.as_object().unwrap().keys().map(String::as_str).collect();
    claves.sort_unstable();
    assert_eq!(claves, esperadas);
}

#[test]
fn ninguna_seccion_de_los_vectores_de_cifrado_queda_sin_cubrir() {
    let v = cripto();
    solo(&v, "_comment version kdf aead signing recovery sealed errors");
    assert_eq!(v["version"], 1);
    for (seccion, claves) in [
        ("kdf", "password salt ops mem master access_key wrap_key"),
        ("aead", "key key_id nonce context plaintext envelope"),
        ("recovery", "key text qr verifier accepted_inputs"),
        ("sealed", "public_key secret_key key_id plaintext envelope"),
    ] {
        lista(&v[seccion]).iter().for_each(|caso| solo(caso, claves));
    }
    for firma in lista(&v["signing"]) {
        solo(
            firma,
            "private_key sign_public fingerprint possession_signature public_key_signature grant note \
             attachment note_v2",
        );
        solo(&firma["grant"], "key_id recipient envelope message signature");
        solo(&firma["note"], "record_uid note_uid rev envelope message signature");
        solo(&firma["attachment"], "record_uid note_uid attachment_uid meta content message signature");
        solo(&firma["note_v2"], "attachments message signature");
    }
    for error in lista(&v["errors"]) {
        solo(
            error,
            match texto(&error["op"]) {
                "decrypt" => "op key context envelope code",
                _ => "op public_key secret_key envelope code",
            },
        );
    }
}

#[test]
fn ninguna_seccion_de_los_vectores_del_expediente_queda_sin_cubrir() {
    let v = expediente();
    solo(
        &v,
        "_comment key key_id record_uid section note addendum task attachment note_attachment \
         addendum_attachment result remote_result consent remote_consent check_note",
    );
    for (seccion, claves) in [
        ("section", "section version data sobre"),
        ("note", "note_uid rev data sobre"),
        ("addendum", "note_uid uid text sobre"),
        ("task", "uid rev sobre text"),
        ("attachment", "uid meta_data meta content_plain content"),
        ("note_attachment", "uid note_uid addendum_uid parent content"),
        ("addendum_attachment", "uid note_uid addendum_uid parent content"),
        ("result", "uid data sobre prueba version_prueba con_alerta"),
        ("remote_result", "link_uid key_id public uid data sobre con_alerta"),
        ("consent", "uid template values text sha256 data sobre"),
        ("remote_consent", "link_uid key_id data uid sobre texto_sha256"),
        ("check_note", "definition cases"),
    ] {
        solo(&v[seccion], claves);
    }
    for caso in lista(&v["check_note"]["cases"]) {
        solo(
            caso,
            if caso.get("error").is_some() { "values complete error" } else { "values complete alerts" },
        );
    }
}
