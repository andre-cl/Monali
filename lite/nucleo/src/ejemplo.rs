//! Datos sintéticos para probar. Ningún nombre ni texto viene de una persona real.

use jiff::ToSpan;
use jiff::tz::TimeZone;

use crate::agenda::{hoy, instante, lunes};
use crate::base::{Boveda, Cita, Paciente};
use crate::{Resultado, llaves};

const NOMBRES: [&str; 10] =
    ["Lucía", "Íñigo", "María José", "Óscar", "Ximena", "Andrés", "Zoé", "Ramón", "Ángela", "Benjamín"];
const APELLIDOS: [&str; 8] =
    ["Prueba", "Núñez", "Ejemplo", "Ávila", "Ficticia", "Muñoz", "Inventado", "Peña"];

const NOTA: &str = "## Motivo de consulta\n\nRefiere **dormir mejor** desde la última sesión y menos \
tensión en el trabajo. ¿Qué cambió? *La rutina de la noche*.\n\n## Plan\n\n- Practicar respiración \
diafragmática dos veces al día\n- Revisar el registro de actividades\n\n1. Agendar la próxima sesión\n\
2. Traer el diario de sueño\n";

/// 60 pacientes, una nota cada uno (la primera, muy larga) y una semana de citas.
pub fn cargar(b: &Boveda) -> Resultado<()> {
    let (zona, inicio) = (TimeZone::system(), lunes(hoy()));
    b.juntos(|| {
        for i in 0..60usize {
            let p = Paciente {
                uid: llaves::uid(),
                nombres: NOMBRES[i % 10].into(),
                apellidos: format!("{} {}", APELLIDOS[i % 8], APELLIDOS[(i / 8 + 3) % 8]),
                telefono: format!("55 0000 {i:04}"),
            };
            b.guardar_paciente(&p)?;
            b.guardar_nota(&p.uid, &if i == 0 { NOTA.repeat(150) } else { NOTA.to_owned() })?;
            if i < 25 {
                let empieza = instante(inicio + (i as i64 % 5).days(), 9 + (i / 5 * 2) as i8, 0, &zona);
                b.agendar(&Cita { paciente: p.uid, inicio: empieza, fin: empieza + 50 * 60 })?;
            }
        }
        Ok(())
    })
}
