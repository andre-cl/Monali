//! Datos sintéticos para probar. Ningún nombre ni texto viene de una persona real.

use jiff::ToSpan;
use jiff::civil::{date, time};
use serde_json::Map;

use crate::agenda::{hoy, lunes};
use crate::base::Boveda;
use crate::citas::{Estado, Pedido};
use crate::finanzas::{Categoria, Gasto};
use crate::horario::{Horario, Regla};
use crate::notas::Borrador;
use crate::pacientes::Paciente;
use crate::pagos::{self, Metodo};
use crate::pais::mx;
use crate::servicios::{Consultorio, Modalidad, Sala, Tipo};
use crate::{Error, Resultado, llaves};

const NOMBRES: [&str; 10] =
    ["Lucía", "Íñigo", "María José", "Óscar", "Ximena", "Andrés", "Zoé", "Ramón", "Ángela", "Benjamín"];
const APELLIDOS: [&str; 8] =
    ["Prueba", "Núñez", "Ejemplo", "Ávila", "Ficticia", "Muñoz", "Inventado", "Peña"];

const NOTA: &str = "## Motivo de consulta\n\nRefiere **dormir mejor** desde la última sesión y menos \
tensión en el trabajo. ¿Qué cambió? *La rutina de la noche*.\n\n## Plan\n\n- Practicar respiración \
diafragmática dos veces al día\n- Revisar el registro de actividades\n\n1. Agendar la próxima sesión\n\
2. Traer el diario de sueño\n";

/// Pacientes con su expediente y una nota (la primera, muy larga; un tercio sin firmar), una semana de citas con algunos
/// anticipos, y dos gastos.
pub fn cargar(b: &Boveda, cuantos: usize) -> Resultado<()> {
    let zona = b.perfil()?.zona();
    let inicio = lunes(hoy(&zona));
    let narrativa =
        b.plantillas()?.into_iter().find(|v| v.plantilla.clave == "narrativa").ok_or(Error::NoEsta)?;
    b.juntos(|| {
        let consultorio = Consultorio {
            nombre: "Consultorio de ejemplo".into(),
            direccion: "Calle Inventada 100".into(),
            ..Default::default()
        };
        let consultorio = b.guardar_consultorio(&consultorio)?;
        let sala = b.guardar_sala(&consultorio, &Sala { nombre: "Sala 1".into(), ..Default::default() })?;
        let tipo = |nombre: &str, precio, color: &str, modalidad| {
            let (nombre, color, prueba) = (nombre.into(), color.into(), String::new());
            b.guardar_tipo(&Tipo {
                uid: String::new(),
                nombre,
                duracion: 50,
                precio,
                color,
                modalidad,
                prueba,
                activo: true,
            })
        };
        let presencial = tipo("Sesión individual", 80_000, "#6A3FB0", Modalidad::Presencial)?;
        let en_linea = tipo("Sesión en línea", 70_000, "#2D6A3E", Modalidad::EnLinea)?;
        if b.horario()?.reglas.is_empty() {
            let regla = |dia| Regla { dia, desde: time(9, 0, 0, 0), hasta: time(20, 0, 0, 0) };
            // Con festivos, para que la semana de ejemplo salga completa.
            b.guardar_horario(&Horario {
                reglas: (0..5).map(regla).collect(),
                descanso: 10,
                festivos: true,
            })?;
        }
        let gasto = |concepto: &str, categoria, monto, mensual| {
            let (concepto, fecha) = (concepto.into(), inicio.first_of_month());
            b.guardar_gasto(&Gasto { concepto, categoria, monto, fecha, mensual, ..Gasto::default() })
        };
        gasto("Renta del consultorio", Categoria::Renta, 650_000, true)?;
        gasto("Hojas y plumones", Categoria::Material, 45_050, false)?;
        for i in 0..cuantos {
            let nacimiento = date(1950 + (i % 60) as i16, 1 + (i % 12) as i8, 1 + (i % 28) as i8);
            let p = Paciente {
                uid: llaves::uid(),
                nombres: NOMBRES[i % 10].into(),
                apellidos: format!("{} {}", APELLIDOS[i % 8], APELLIDOS[(i / 8 + 3) % 8]),
                fecha_nacimiento: Some(nacimiento),
                sexo: ["F", "M", "X", ""][i % 4].into(),
                telefono: format!("55 0000 {i:04}"),
                email: format!("paciente{i}@ejemplo.mx"),
                domicilio: format!("Calle Inventada {i}, Ciudad de México"),
                pais: mx::Ficha { curp: mx::curp_inventada(nacimiento, i) },
                ..Paciente::default()
            };
            b.guardar_paciente(&p)?;
            let expediente = b.nuevo_expediente(&[&p.uid])?;
            let texto = if i == 0 { NOTA.repeat(150) } else { NOTA.to_owned() };
            let campos = Map::from_iter([
                ("nota".into(), texto.into()),
                ("riesgo_suicida".into(), (i % 9 == 4).into()),
            ]);
            let nota = Borrador {
                uid: None,
                expediente: &expediente,
                plantilla: &narrativa.uid,
                version: narrativa.numero,
                campos: &campos,
            };
            if i % 3 == 0 {
                b.guardar_nota(&nota)?
            } else {
                b.firmar_nota(&nota)?
            };
            if i < 25 {
                let dia = inicio + (i as i64 % 5).days();
                let pedido = Pedido {
                    paciente: &p.uid,
                    tipo: if i % 4 == 3 { &en_linea } else { &presencial },
                    sala: (i % 4 != 3).then_some(&*sala),
                    inicio: dia.at(9 + (i / 5 * 2) as i8, 0, 0, 0),
                    estado: if i % 3 == 0 { Estado::Solicitada } else { Estado::Confirmada },
                };
                match b.agendar(&pedido) {
                    Ok(cita) if i % 3 == 1 => {
                        b.cobrar(&cita, 30_000, pagos::Tipo::Anticipo, Metodo::Transferencia)?;
                    }
                    // El horario que ya había no la admite: el ejemplo no lo cambia.
                    Ok(_) | Err(Error::Dato(_)) => {}
                    Err(otro) => return Err(otro),
                }
            }
        }
        Ok(())
    })
}
