//! Quién usa Lite y cómo lo quiere. En la base van en sobres: el nombre y la carpeta son datos personales.

use jiff::tz::TimeZone;
use serde::{Deserialize, Serialize};

use crate::pais::mx;
use crate::{Error, Resultado};

/// Sin `Debug`: son datos personales.
#[derive(Clone, PartialEq, Serialize, Deserialize)]
pub struct Perfil {
    pub nombre: String,
    /// Vacía mientras no la escriba.
    pub cedula: String,
    pub consultorio: String,
    /// Nombre de la IANA: `America/Mexico_City`.
    pub zona: String,
}

impl Perfil {
    /// Sin espacios de sobra y con todo válido, o qué campo está mal.
    pub fn limpio(&self) -> Resultado<Self> {
        let p = Self {
            nombre: self.nombre.trim().into(),
            cedula: self.cedula.trim().into(),
            consultorio: self.consultorio.trim().into(),
            zona: self.zona.trim().into(),
        };
        if p.nombre.is_empty() {
            return Err(Error::Dato("nombre"));
        }
        if !p.cedula.is_empty() && !mx::cedula_valida(&p.cedula) {
            return Err(Error::Dato("cedula"));
        }
        TimeZone::get(&p.zona).map_err(|_| Error::Dato("zona"))?;
        Ok(p)
    }

    pub fn zona(&self) -> TimeZone {
        TimeZone::get(&self.zona).unwrap_or_else(|_| TimeZone::system())
    }

    /// Lo que una contraseña no debe llevar.
    pub(crate) fn conocidas(&self) -> [&str; 3] {
        [&self.nombre, &self.cedula, &self.consultorio]
    }
}

/// La zona del equipo, para empezar.
pub fn zona_del_equipo() -> String {
    TimeZone::system().iana_name().unwrap_or("America/Mexico_City").into()
}

/// Primero las del país; después todas las que conoce el programa, en orden.
pub fn zonas() -> Vec<String> {
    let mut otras: Vec<String> = jiff::tz::db()
        .available()
        .map(|z| z.to_string())
        .filter(|z| (z.contains('/') || z == "UTC") && !mx::ZONAS.contains(&z.as_str()))
        .collect();
    otras.sort_unstable();
    mx::ZONAS.iter().map(|z| (*z).to_owned()).chain(otras).collect()
}

/// Sin `Debug`: la ruta de la carpeta puede llevar un nombre.
#[derive(Clone, PartialEq, Serialize, Deserialize)]
pub struct Ajustes {
    /// Minutos sin actividad antes de bloquear; 0, nunca.
    pub bloqueo: u32,
    pub carpeta: Option<String>,
    pub automatico: bool,
    /// Cuántos respaldos se quedan en la carpeta.
    pub conservar: u32,
    /// Con cuál empieza una nota nueva; vacía, la primera incluida.
    #[serde(default)]
    pub plantilla: String,
}

impl Default for Ajustes {
    fn default() -> Self {
        Self { bloqueo: 5, carpeta: None, automatico: true, conservar: 14, plantilla: String::new() }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn el_perfil_se_guarda_limpio_o_dice_que_campo_esta_mal() {
        let p = |nombre: &str, cedula: &str, zona: &str| Perfil {
            nombre: nombre.into(),
            cedula: cedula.into(),
            consultorio: " Consultorio Sintético ".into(),
            zona: zona.into(),
        };
        let bueno = p(" Mariana Sintética ", " 1234567 ", "America/Tijuana").limpio().ok().unwrap();
        assert_eq!(bueno.conocidas(), ["Mariana Sintética", "1234567", "Consultorio Sintético"]);
        assert_eq!(bueno.zona().iana_name(), Some("America/Tijuana"));
        assert!(p("Mariana", "", "UTC").limpio().is_ok());
        for (malo, campo) in [
            (p(" ", "", "UTC"), "nombre"),
            (p("Mariana", "12", "UTC"), "cedula"),
            (p("Mariana", "", "Luna/Mar"), "zona"),
        ] {
            assert!(matches!(malo.limpio(), Err(Error::Dato(c)) if c == campo));
        }
    }

    #[test]
    fn de_fabrica_se_bloquea_a_los_cinco_minutos() {
        assert_eq!(Ajustes::default().bloqueo, 5);
    }

    #[test]
    fn la_zona_del_equipo_y_las_de_mexico_estan_en_la_lista() {
        let zonas = zonas();
        assert_eq!(zonas[0], "America/Mexico_City");
        assert!(zonas.iter().any(|z| z == "UTC"));
        assert!(zonas[..12].iter().all(|z| TimeZone::get(z).is_ok()));
        let mut unicas = zonas.clone();
        unicas.sort_unstable();
        unicas.dedup();
        assert_eq!(unicas.len(), zonas.len());
        assert!(TimeZone::get(&zona_del_equipo()).is_ok());
    }
}
