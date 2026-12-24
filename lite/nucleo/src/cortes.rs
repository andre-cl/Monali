//! Un apagón en cada paso: en cada `paso(…)` se copia la carpeta como estaba y se abre la copia; y en otra
//! vuelta se hace fallar ese paso y se abre la original.

use std::cell::RefCell;
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::rc::Rc;

use jiff::civil::date;

use crate::adjuntos::Destino;
use crate::base::{Boveda, Entrada, existe};
use crate::bitacora::{Accion, Estado};
use crate::esquema::MIGRACIONES;
use crate::notas::{Borrador, Firma};
use crate::pruebas::*;
use crate::secciones::{Contenido, Seccion};
use crate::tareas::Tarea;
use crate::{Error, Resultado, esquema, respaldo};

const NUEVO: [u8; 32] = [9; 32];

type Accionar = fn(&Path) -> Resultado<()>;

struct Caso {
    nombre: &'static str,
    preparar: fn(&Path),
    accion: Accionar,
    /// Lo que debe cumplir la carpeta después de un corte.
    comprobar: fn(&Path),
}

/// Copia la carpeta y sus subcarpetas, sin el candado ni el índice del WAL: SQLite lo rehace, y Windows
/// no deja leerlos.
fn copiar(de: &Path, a: &Path) {
    fs::create_dir_all(a).unwrap();
    for archivo in fs::read_dir(de).unwrap() {
        let archivo = archivo.unwrap();
        let (ruta, nombre) = (archivo.path(), archivo.file_name());
        if ruta.is_dir() {
            copiar(&ruta, &a.join(nombre));
        } else if nombre != "candado" && !nombre.to_string_lossy().ends_with("-shm") {
            fs::copy(ruta, a.join(nombre)).unwrap();
        }
    }
}

fn datos(dir: &Path) -> PathBuf {
    dir.join("datos")
}

fn usb(dir: &Path) -> PathBuf {
    dir.join("usb")
}

/// Junto a la carpeta de datos, para que cada corte lo copie como estaba.
fn llavero(datos: &Path) -> Llavero {
    Llavero::en(datos.parent().unwrap())
}

/// La base abierta está completa y su bitácora también, y un corte no se confunde con una copia vieja.
fn sana(b: &Boveda) {
    let p = b.pacientes().unwrap().remove(0);
    assert_eq!(nota_de(b, &p.uid), NOTA);
    b.atestiguar(&llavero(&b.dir));
    assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Integra(_)));
}

fn preparar(dir: &Path) {
    let (b, _) = llena(&datos(dir));
    b.renovar(&llavero(&b.dir));
    fs::create_dir(usb(dir)).unwrap();
}

fn cambiar(dir: &Path, clave: Option<&str>, kit: Option<&[u8; 32]>) -> Resultado<()> {
    // Una copia previa a migrar, que también abre con lo de antes.
    let b = abre(&datos(dir), CLAVE)?;
    esquema::copiar(&b.con, &datos(dir).join("antes-de-migrar-v0.sqlite3"))?;
    b.cambiar_con(Entrada::Clave(CLAVE), clave, kit, BARATO)
}

/// Exactamente una contraseña y un kit abren: los de antes o los nuevos, nunca una mezcla sin salida.
fn abre_con_uno(dir: &Path) {
    let dir = &datos(dir);
    let abren = [Entrada::Clave(CLAVE), Entrada::Clave(OTRA), Entrada::Kit(&KIT), Entrada::Kit(&NUEVO)]
        .map(|con| Boveda::abrir(dir, con).map(|b| sana(&b)).is_ok());
    assert!(abren[0] != abren[1] && abren[2] != abren[3], "{abren:?}");
}

const CASOS: [Caso; 11] = [
    Caso {
        nombre: "crear",
        preparar: |_| (),
        accion: |dir| crear(&datos(dir)).map(drop),
        comprobar: |dir| {
            if !existe(&datos(dir)) {
                crear(&datos(dir)).unwrap();
            }
            for con in [Entrada::Clave(CLAVE), Entrada::Kit(&KIT)] {
                let b = Boveda::abrir(&datos(dir), con).unwrap();
                assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Integra(_)));
            }
        },
    },
    Caso {
        nombre: "escribir",
        preparar,
        accion: |dir| {
            let b = abre(&datos(dir), CLAVE)?;
            let p = b.pacientes()?.remove(0);
            let e = b.ver_paciente(&p.uid)?.remove(0).uid;
            escribir_nota(&b, &e, NOTA)?;
            let a_medias = Contenido { texto: "Trastabillando".into(), ..Default::default() };
            b.guardar_borrador(&e, Seccion::Historia, &a_medias)?;
            b.guardar_seccion(&e, Seccion::Historia, &a_medias)?;
            let campos = serde_json::json!({ "nota": NOTA, "riesgo_suicida": true });
            let nota = en_narrativa(&b, &e, &campos);
            let uid = b.guardar_nota(&nota)?;
            adjunta(&b, Destino::Expediente(&e), "Genograma.pdf", "relojeros")?;
            adjunta(&b, Destino::Nota(&uid), "Radiografía.pdf", "Escoliosis")?;
            let firmada = b.firmar_nota(&Borrador { uid: Some(&uid), ..nota })?;
            adjunta(&b, Destino::Anexo(&firmada), "Autorretrato.pdf", "estraza")?;
            b.anexar(&firmada, "crepúsculo")?;
            let (descripcion, expediente) = (Some("Caminata vespertina".into()), e.clone());
            b.guardar_tarea(&Tarea { descripcion, expediente, ..Default::default() })?;
            b.guardar_plantilla(None, propia())?;
            agenda_completa(&b, &p.uid)
        },
        // Cada cosa quedó completa o no quedó: ni una nota sin firma, ni una sección sin guardar ni apartada.
        comprobar: |dir| {
            let b = abre(&datos(dir), CLAVE).unwrap();
            sana(&b);
            let e = b.ver_paciente(&b.pacientes().unwrap()[0].uid).unwrap().remove(0).uid;
            let notas = b.notas(&e).unwrap();
            assert!(notas.iter().all(|n| n.contenido.is_some()));
            assert!(notas.iter().filter_map(|n| n.firmada).all(|(_, firma)| firma == Firma::Verifica));
            let hay = notas.iter().any(|n| n.firmada.is_some());
            let guardada = !b.versiones(&e, Seccion::Historia).unwrap().is_empty();
            assert!(guardada || !hay, "se escriben en orden");
            assert!(!(guardada && b.borrador(&e, Seccion::Historia).unwrap().is_some()));
            let adjuntos = b.adjuntos(&e).unwrap();
            assert!(adjuntos.iter().all(|a| dice(&b, &a.uid).is_ok()));
            assert!(b.tareas(&e).unwrap().iter().all(|t| t.descripcion.is_some()));
            // Una serie está completa o no está.
            let citas = b.citas(0, i64::MAX).unwrap();
            assert!([0, 3].contains(&citas.iter().filter(|c| c.serie.is_some()).count()));
            // Un pago está completo, con su número y su evento, o no está.
            let mut pagos: Vec<_> = citas.iter().flat_map(|c| b.cuenta(&c.uid).unwrap().pagos).collect();
            pagos.sort_by_key(|p| p.numero);
            assert!(pagos.iter().map(|p| p.numero).eq(1..=pagos.len() as i64));
            let eventos = b.eventos(&Default::default(), 10_000).unwrap();
            let con = |accion, objeto: &str| {
                eventos
                    .iter()
                    .filter(|e| e.accion == accion && (objeto.is_empty() || e.objeto == objeto))
                    .count()
            };
            for p in &pagos {
                assert_eq!(con("pago.alta", &p.uid), 1);
                assert_eq!(con("pago.anular", &p.uid), usize::from(p.anulado.is_some()));
            }
            assert_eq!(con("pago.alta", ""), pagos.len());
            let gastos = b.gastos(date(2026, 1, 1), date(2027, 1, 1)).unwrap();
            assert_eq!(con("gasto.alta", ""), gastos.len());
            b.tipos().unwrap();
            b.consultorios().unwrap();
            b.horario().unwrap();
        },
    },
    Caso {
        nombre: "descargar",
        preparar: |dir| {
            preparar(dir);
            let b = abre(&datos(dir), CLAVE).unwrap();
            let e = b.ver_paciente(&b.pacientes().unwrap()[0].uid).unwrap().remove(0).uid;
            adjunta(&b, Destino::Expediente(&e), "Genograma.pdf", "relojeros").unwrap();
            fs::create_dir(dir.join("fuera")).unwrap();
            fs::write(dir.join("fuera/copia.pdf"), "otra cosa").unwrap();
        },
        accion: |dir| {
            let b = abre(&datos(dir), CLAVE)?;
            let e = b.ver_paciente(&b.pacientes()?[0].uid)?.remove(0).uid;
            let adjunto = b.abrir_adjunto(&b.adjuntos(&e)?[0].uid)?;
            b.descargar(&adjunto, &dir.join("fuera/copia.pdf"))
        },
        // Con el nombre que eligió la persona está lo de antes o la copia completa, nunca una a medias.
        comprobar: |dir| {
            sana(&abre(&datos(dir), CLAVE).unwrap());
            let copia = fs::read_to_string(dir.join("fuera/copia.pdf")).unwrap();
            assert!(["otra cosa", "%PDF-1.7 relojeros"].contains(&&*copia), "{copia}");
        },
    },
    Caso {
        nombre: "atestiguar",
        preparar,
        accion: |dir| {
            let b = abre(&datos(dir), CLAVE)?;
            b.atestiguar(&llavero(&b.dir));
            b.registrar(Accion::VerBitacora, "", &[])?;
            b.atestiguar(&llavero(&b.dir));
            Ok(())
        },
        comprobar: |dir| sana(&abre(&datos(dir), CLAVE).unwrap()),
    },
    Caso {
        nombre: "atestiguar una carpeta regresada",
        preparar: |dir| {
            preparar(dir);
            copiar(&datos(dir), &dir.join("vieja"));
            let b = abre(&datos(dir), CLAVE).unwrap();
            // Entrar otra vez en el mismo milisegundo daría un evento idéntico; este no se repite.
            b.registrar(Accion::VerBitacora, "", &[]).unwrap();
            b.atestiguar(&llavero(&b.dir));
            drop(b);
            fs::remove_dir_all(datos(dir)).unwrap();
            fs::rename(dir.join("vieja"), datos(dir)).unwrap();
        },
        accion: |dir| {
            let b = abre(&datos(dir), CLAVE)?;
            b.atestiguar(&llavero(&b.dir));
            Ok(())
        },
        // El aviso no se pierde: o ya está escrito, o el testigo sigue ahí para la próxima vez.
        comprobar: |dir| {
            let b = abre(&datos(dir), CLAVE).unwrap();
            b.atestiguar(&llavero(&b.dir));
            assert!(matches!(b.verificar_bitacora().unwrap(), Estado::Cortada(_)));
        },
    },
    Caso {
        nombre: "migrar",
        preparar,
        accion: |dir| migrar(dir).map(drop),
        comprobar: |dir| {
            // Si no alcanzó a migrar, el programa anterior todavía la abre.
            if esquema::version(&datos(dir).join("expedientes.sqlite3"), 4).unwrap() == 3 {
                sana(&abre(&datos(dir), CLAVE).unwrap());
            }
            sana(&migrar(dir).unwrap());
        },
    },
    Caso {
        nombre: "cambiar la contraseña",
        preparar,
        accion: |dir| cambiar(dir, Some(OTRA), None),
        comprobar: abre_con_uno,
    },
    Caso {
        nombre: "cambiar el kit",
        preparar,
        accion: |dir| cambiar(dir, None, Some(&NUEVO)),
        comprobar: abre_con_uno,
    },
    Caso {
        nombre: "recuperar",
        preparar,
        accion: |dir| cambiar(dir, Some(OTRA), Some(&NUEVO)),
        comprobar: abre_con_uno,
    },
    Caso {
        nombre: "respaldar",
        preparar,
        accion: |dir| respaldar(dir),
        comprobar: |dir| {
            sana(&abre(&datos(dir), CLAVE).unwrap());
            // Lo que tiene nombre de respaldo está completo, y un corte no estorba al siguiente.
            for _ in 0..2 {
                for (nombre, _) in archivos(&usb(dir)) {
                    if nombre.ends_with(respaldo::EXTENSION) {
                        let a = tempfile::tempdir().unwrap();
                        let (ruta, a) = (usb(dir).join(nombre), datos(a.path()));
                        let clave = Entrada::Clave(CLAVE);
                        sana(&respaldo::restaurar(&ruta, &a, clave, &llavero(&a)).unwrap());
                    }
                }
                respaldar(dir).unwrap();
                assert!(archivos(&usb(dir)).iter().all(|(n, _)| n.ends_with(respaldo::EXTENSION)));
            }
        },
    },
    Caso {
        nombre: "restaurar",
        preparar: |dir| {
            preparar(dir);
            respaldar(dir).unwrap();
            // El testigo ya va adelante del respaldo.
            sana(&abre(&datos(dir), CLAVE).unwrap());
            abre(&datos(dir), CLAVE).unwrap().atestiguar(&llavero(&datos(dir)));
            fs::remove_dir_all(datos(dir)).unwrap();
        },
        accion: restaurar,
        comprobar: |dir| {
            if !existe(&datos(dir)) {
                restaurar(dir).unwrap();
            }
            sana(&abre(&datos(dir), CLAVE).unwrap());
        },
    },
];

fn migrar(dir: &Path) -> Resultado<Boveda> {
    let cuarta: esquema::Migracion =
        |tx, _| Ok(tx.execute_batch("CREATE TABLE otra (uid TEXT PRIMARY KEY) STRICT")?);
    let candado = fs::File::create(datos(dir).join("candado"))?;
    Boveda::abrir_con(&datos(dir), Entrada::Clave(CLAVE), candado, &[MIGRACIONES, &[cuarta]].concat())
}

fn respaldar(dir: &Path) -> Resultado<()> {
    respaldo::crear(&abre(&datos(dir), CLAVE)?, &usb(dir), 3).map(drop)
}

fn restaurar(dir: &Path) -> Resultado<()> {
    let ruta = usb(dir).join(&archivos(&usb(dir))[0].0);
    let datos = datos(dir);
    respaldo::restaurar(&ruta, &datos, Entrada::Clave(CLAVE), &llavero(&datos)).map(drop)
}

#[test]
fn un_corte_en_cada_paso_deja_una_base_que_abre() {
    let mut vistos = BTreeSet::new();
    for Caso { nombre, preparar, accion, comprobar } in CASOS {
        // Primera vuelta: la carpeta como la dejaría un apagón en cada paso.
        let (dir, copias) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        preparar(dir.path());
        let pasos = Rc::new(RefCell::new(vec![]));
        let gancho = {
            let (pasos, de, a) = (Rc::clone(&pasos), dir.path().to_owned(), copias.path().to_owned());
            move |paso| {
                copiar(&de, &a.join(pasos.borrow().len().to_string()));
                pasos.borrow_mut().push(paso);
                Ok(())
            }
        };
        en_cada_paso(gancho, || accion(dir.path())).unwrap();
        comprobar(dir.path());
        let pasos = pasos.take();
        assert!(!pasos.is_empty(), "{nombre}");
        for (i, paso) in pasos.iter().enumerate() {
            println!("{nombre}: corte en «{paso}»");
            let copia = copias.path().join(i.to_string());
            for carpeta in [datos(&copia), usb(&copia)] {
                if carpeta.exists() {
                    nada_legible(&carpeta);
                }
            }
            comprobar(&copia);
        }

        // Segunda: ese paso falla (disco lleno, USB desconectada) y el programa sigue.
        for (i, paso) in pasos.iter().enumerate() {
            println!("{nombre}: falla en «{paso}»");
            let dir = tempfile::tempdir().unwrap();
            preparar(dir.path());
            let mut faltan = i;
            let gancho = move |_| match faltan.checked_sub(1) {
                Some(n) => {
                    faltan = n;
                    Ok(())
                }
                None => Err(Error::Archivo(std::io::ErrorKind::StorageFull.into())),
            };
            let _ = en_cada_paso(gancho, || accion(dir.path()));
            comprobar(dir.path());
        }
        vistos.extend(pasos);
    }

    // Un paso nuevo que ningún caso recorra hace fallar la prueba.
    let fuentes = [
        include_str!("adjuntos.rs"),
        include_str!("base.rs"),
        include_str!("disco.rs"),
        include_str!("esquema.rs"),
        include_str!("respaldo.rs"),
        include_str!("testigo.rs"),
    ]
    .concat();
    let todos: BTreeSet<_> =
        fuentes.split("paso(\"").skip(1).filter_map(|resto| resto.split('"').next()).collect();
    assert_eq!(vistos, todos);
}
