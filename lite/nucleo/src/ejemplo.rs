//! Datos sintéticos para probar. Ningún nombre ni texto viene de una persona real.

use jiff::ToSpan;
use jiff::civil::date;
use serde_json::Map;

use crate::agenda::{hoy, instante, lunes};
use crate::base::{Boveda, Cita};
use crate::notas::Borrador;
use crate::pacientes::Paciente;
use crate::pais::mx;
use crate::{Error, Resultado, llaves};

const NOMBRES: [&str; 10] =
    ["Lucía", "Íñigo", "María José", "Óscar", "Ximena", "Andrés", "Zoé", "Ramón", "Ángela", "Benjamín"];
const APELLIDOS: [&str; 8] =
    ["Prueba", "Núñez", "Ejemplo", "Ávila", "Ficticia", "Muñoz", "Inventado", "Peña"];

const NOTA: &str = "## Motivo de consulta\n\nRefiere **dormir mejor** desde la última sesión y menos \
tensión en el trabajo. ¿Qué cambió? *La rutina de la noche*.\n\n## Plan\n\n- Practicar respiración \
diafragmática dos veces al día\n- Revisar el registro de actividades\n\n1. Agendar la próxima sesión\n\
2. Traer el diario de sueño\n";

/// Pacientes con su expediente y una nota (la primera, muy larga; un tercio sin firmar), y una semana de citas.
pub fn cargar(b: &Boveda, cuantos: usize) -> Resultado<()> {
    let zona = b.perfil()?.zona();
    let inicio = lunes(hoy(&zona));
    let narrativa =
        b.plantillas()?.into_iter().find(|v| v.plantilla.clave == "narrativa").ok_or(Error::NoEsta)?;
    b.juntos(|| {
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
                let empieza = instante(inicio + (i as i64 % 5).days(), 9 + (i / 5 * 2) as i8, 0, &zona);
                b.agendar(&Cita { paciente: p.uid, inicio: empieza, fin: empieza + 50 * 60 })?;
            }
        }
        Ok(())
    })
}
