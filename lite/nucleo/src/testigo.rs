//! El testigo: el último evento de la bitácora, apuntado también fuera de la carpeta de datos.
//!
//! El archivo `ancla` vive junto a la base, y quien regresa toda la carpeta a una copia vieja se lo lleva.
//! El testigo no: la ventana lo guarda en el llavero del sistema. Se compara y se renueva al entrar, al
//! verificar, al respaldar, al bloquear y al cerrar. Entre una vez y otra se queda atrás, y no importa:
//! es bueno mientras el evento que señala siga en la base.
//!
//! Que falte no prueba nada (otra computadora, un llavero nuevo): se dice que no se pudo comprobar.

use rusqlite::OptionalExtension;

use crate::Resultado;
use crate::base::Boveda;
use crate::bitacora::{Accion, Senal};
use crate::disco::paso;

/// Un lugar fuera de la carpeta de datos. No debe tardar ni preguntarle nada a la persona.
pub trait Testigo {
    fn leer(&self, nombre: &str) -> Apunte;
    /// `true` si quedó guardado en lugar del anterior.
    fn escribir(&self, nombre: &str, renglon: &str) -> bool;
}

/// Lo que respondió el testigo. Ni el nombre ni el renglón dicen de quién son.
pub enum Apunte {
    Hay(String),
    NoHay,
    /// No contestó, o está bloqueado.
    NoSeSabe,
}

/// Qué se sabe del testigo desde que se abrió la base.
#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub(crate) enum Cotejo {
    /// Nadie ha preguntado.
    #[default]
    Pendiente,
    Hecho,
    NoSeSabe,
    /// No estaba o no era nuestro. Aunque ya haya otro, lo de antes no se pudo comparar.
    Perdido,
}

impl Boveda {
    /// Compara la base con el testigo y lo renueva. No devuelve error: el llavero no debe impedir trabajar.
    /// Lo que encuentra queda en la bitácora, y lo dice `verificar_bitacora`.
    pub fn atestiguar(&self, testigo: &dyn Testigo) {
        // Si no se pudo leer, o no se pudo anotar lo que se encontró, el testigo de antes se queda.
        if matches!(self.cotejar(testigo), Ok(true)) {
            self.renovar(testigo);
        }
    }

    pub(crate) fn renovar(&self, testigo: &dyn Testigo) {
        let _ = self.bitacora.renovar(&self.con, testigo);
    }

    /// `true` si ya se puede renovar.
    fn cotejar(&self, testigo: &dyn Testigo) -> Resultado<bool> {
        let perdido = self.cotejo.get() == Cotejo::Perdido;
        let senal = match testigo.leer(&self.bitacora.nombre_testigo()) {
            Apunte::NoSeSabe => {
                if !perdido {
                    self.cotejo.set(Cotejo::NoSeSabe);
                }
                return Ok(false);
            }
            Apunte::NoHay => Senal::Ajena,
            Apunte::Hay(renglon) => self.bitacora.comparar(&self.con, &renglon)?,
        };
        let perdido = match senal {
            Senal::Buena => perdido,
            Senal::Falta(id) if !self.restaurada_sin_renovar()? => {
                self.avisar_que_falta(id)?;
                perdido
            }
            _ => {
                if !perdido {
                    self.registrar(Accion::SinTestigo, "", &[])?;
                }
                true
            }
        };
        self.cotejo.set(if perdido { Cotejo::Perdido } else { Cotejo::Hecho });
        paso("testigo: comparado")?;
        Ok(true)
    }

    /// Una vez por cada evento que falta, aunque el testigo no se deje renovar.
    fn avisar_que_falta(&self, id: i64) -> Resultado<()> {
        let consulta = "SELECT EXISTS (SELECT 1 FROM evento WHERE accion = ? AND datos = ?)";
        let datos = [Accion::Cortada.codigo(), &format!("{{\"testigo\":{id}}}")];
        if self.con.query_row(consulta, datos, |f| f.get(0))? {
            return Ok(());
        }
        self.registrar(Accion::Cortada, "", &[("testigo", id)])
    }

    /// Se restauró un respaldo y el testigo no se pudo renovar: el que hay es de antes y no prueba nada.
    fn restaurada_sin_renovar(&self) -> Resultado<bool> {
        let consulta = "SELECT datos FROM evento WHERE accion IN (?, ?) ORDER BY id DESC LIMIT 1";
        let acciones = [Accion::Restaurar, Accion::SinTestigo].map(Accion::codigo);
        let datos: Option<String> = self.con.query_row(consulta, acciones, |f| f.get(0)).optional()?;
        Ok(datos.is_some_and(|d| d == r#"{"testigo":0}"#))
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::path::{Path, PathBuf};

    use super::*;
    use crate::base::Entrada;
    use crate::bitacora::{Estado, Filtro};
    use crate::pruebas::{CLAVE, KIT, Llavero, abre, crear, llena};
    use crate::respaldo;

    /// Carpetas `datos` y `usb`, y un llavero de mentira aparte.
    struct Equipo {
        raiz: tempfile::TempDir,
        llavero: Llavero,
    }

    impl Equipo {
        /// Con una cuenta que ya se cerró una vez: 1 alta … 5 cita.
        fn nuevo() -> Self {
            let raiz = tempfile::tempdir().unwrap();
            let llavero = Llavero::en(raiz.path());
            let equipo = Self { raiz, llavero };
            fs::create_dir(equipo.de("usb")).unwrap();
            let (b, _) = llena(&equipo.datos());
            b.renovar(&equipo.llavero);
            equipo
        }

        fn de(&self, nombre: &str) -> PathBuf {
            self.raiz.path().join(nombre)
        }

        fn datos(&self) -> PathBuf {
            self.de("datos")
        }

        fn entrar(&self) -> Boveda {
            let b = abre(&self.datos(), CLAVE).unwrap();
            b.atestiguar(&self.llavero);
            b
        }

        /// Entra y sale, y dice qué encuentra Verificar.
        fn verificar(&self) -> Estado {
            let b = self.entrar();
            let estado = b.verificar_bitacora().unwrap();
            b.atestiguar(&self.llavero);
            estado
        }

        fn guardar_carpeta(&self, nombre: &str) {
            copiar(&self.datos(), &self.de(nombre));
        }

        fn regresar_carpeta(&self, nombre: &str) {
            fs::remove_dir_all(self.datos()).unwrap();
            copiar(&self.de(nombre), &self.datos());
        }
    }

    fn copiar(de: &Path, a: &Path) {
        fs::create_dir_all(a).unwrap();
        for archivo in fs::read_dir(de).unwrap() {
            let archivo = archivo.unwrap();
            fs::copy(archivo.path(), a.join(archivo.file_name())).unwrap();
        }
    }

    fn avisos(b: &Boveda, codigo: &str) -> Vec<String> {
        let eventos = b.eventos(&Filtro { grupo: "bitacora", ..Filtro::default() }, 99).unwrap();
        eventos.into_iter().filter(|e| e.accion == codigo).map(|e| e.datos).collect()
    }

    #[test]
    fn regresar_la_carpeta_completa_se_detecta_y_queda_escrito() {
        let e = Equipo::nuevo();
        e.guardar_carpeta("vieja");
        assert_eq!(e.verificar(), Estado::Integra(7), "sin tocarla no hay nada que decir");
        e.regresar_carpeta("vieja");
        assert_eq!(e.verificar(), Estado::Cortada(7), "6 es entrar, y 7 el aviso");
        // El testigo ya señala otro evento, pero el aviso se quedó en la cadena, y una sola vez.
        assert_eq!(e.verificar(), Estado::Cortada(7));
        assert_eq!(avisos(&e.entrar(), "bitacora.cortada"), [r#"{"testigo":7}"#]);
    }

    #[test]
    fn tambien_si_la_copia_vieja_ya_tiene_mas_eventos_que_el_testigo() {
        let e = Equipo::nuevo();
        e.guardar_carpeta("vieja");
        e.verificar();
        e.regresar_carpeta("vieja");
        // Alguien la usa sin el llavero antes de volver: el evento 7 existe, pero es otro.
        for _ in 0..4 {
            drop(abre(&e.datos(), CLAVE).unwrap());
        }
        assert_eq!(e.verificar(), Estado::Cortada(11));
    }

    #[test]
    fn un_testigo_atrasado_es_bueno() {
        let e = Equipo::nuevo();
        // La app se cerró a la fuerza varias veces: el testigo se quedó en el evento 5.
        for _ in 0..3 {
            drop(abre(&e.datos(), CLAVE).unwrap());
        }
        assert_eq!(e.verificar(), Estado::Integra(10));
        assert!(e.llavero.renglon().unwrap().starts_with("10 "), "y se puso al día");
    }

    #[test]
    fn un_testigo_borrado_o_inventado_no_acusa_a_nadie_ni_dice_que_todo_esta_bien() {
        let otra = Equipo::nuevo();
        let de_otra_cuenta = otra.llavero.renglon().unwrap();
        for apunte in [None, Some(""), Some("hola"), Some("5 00 00\n"), Some(&de_otra_cuenta)] {
            let e = Equipo::nuevo();
            e.guardar_carpeta("vieja");
            e.verificar();
            e.regresar_carpeta("vieja");
            e.llavero.poner(apunte);
            let b = e.entrar();
            b.atestiguar(&e.llavero);
            // Ya hay otro testigo, pero con el de antes no se pudo comparar.
            assert_eq!(b.verificar_bitacora().unwrap(), Estado::SinTestigo(8), "{apunte:?}");
            assert_eq!(avisos(&b, "bitacora.sin_testigo"), ["{}"], "queda escrito una vez");
            e.llavero.lee.set(false);
            b.atestiguar(&e.llavero);
            assert_eq!(b.verificar_bitacora().unwrap(), Estado::SinTestigo(9));
            e.llavero.lee.set(true);
            b.atestiguar(&e.llavero);
            drop(b);
            assert_eq!(e.verificar(), Estado::Integra(11), "desde el nuevo testigo, sí");
        }
    }

    #[test]
    fn si_no_hay_testigo_ni_se_deja_guardar_se_anota_una_vez_por_sesion() {
        let e = Equipo::nuevo();
        e.llavero.poner(None);
        e.llavero.escribe.set(false);
        let b = e.entrar();
        b.atestiguar(&e.llavero);
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::SinTestigo(8));
        assert_eq!(avisos(&b, "bitacora.sin_testigo").len(), 1);
    }

    /// El archivo `ancla` está a la mano de cualquiera: que no sirva como testigo.
    #[test]
    fn el_ancla_no_se_puede_poner_como_testigo() {
        let e = Equipo::nuevo();
        let ancla = fs::read_to_string(e.datos().join("ancla")).unwrap();
        e.llavero.poner(Some(&ancla));
        assert_eq!(e.verificar(), Estado::SinTestigo(8));
    }

    #[test]
    fn un_testigo_que_no_contesta_no_estorba_y_se_dice() {
        let e = Equipo::nuevo();
        e.guardar_carpeta("vieja");
        e.verificar();
        let antes = e.llavero.renglon();
        e.regresar_carpeta("vieja");
        e.llavero.lee.set(false);
        let b = e.entrar();
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::SinTestigo(7));
        assert!(avisos(&b, "bitacora.sin_testigo").is_empty(), "no hay nada que anotar en cada entrada");
        assert_eq!(e.llavero.renglon(), antes, "no se pisa lo que no se pudo leer");
        // En cuanto contesta, sí se detecta.
        e.llavero.lee.set(true);
        b.atestiguar(&e.llavero);
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::Cortada(8));
    }

    #[test]
    fn un_testigo_que_deja_de_contestar_tambien_se_dice() {
        let e = Equipo::nuevo();
        let b = e.entrar();
        e.llavero.lee.set(false);
        b.atestiguar(&e.llavero);
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::SinTestigo(7));
    }

    #[test]
    fn un_testigo_que_no_guarda_se_queda_con_el_anterior() {
        let e = Equipo::nuevo();
        e.llavero.escribe.set(false);
        assert_eq!(e.verificar(), Estado::Integra(7));
        e.guardar_carpeta("vieja");
        assert!(e.llavero.renglon().unwrap().starts_with("5 "));
        e.llavero.escribe.set(true);
        e.verificar();
        e.regresar_carpeta("vieja");
        e.llavero.escribe.set(false);
        assert_eq!(e.verificar(), Estado::Cortada(9));
        assert_eq!(e.verificar(), Estado::Cortada(9));
        assert_eq!(avisos(&e.entrar(), "bitacora.cortada").len(), 1, "no se repite por lo mismo");
    }

    #[test]
    fn si_el_aviso_no_se_puede_escribir_el_testigo_se_queda_para_la_proxima() {
        let e = Equipo::nuevo();
        e.guardar_carpeta("vieja");
        e.verificar();
        let antes = e.llavero.renglon();
        e.regresar_carpeta("vieja");
        let b = abre(&e.datos(), CLAVE).unwrap();
        b.con.execute_batch("PRAGMA query_only = ON").unwrap();
        b.atestiguar(&e.llavero);
        assert_eq!(e.llavero.renglon(), antes);
        drop(b);
        assert_eq!(e.verificar(), Estado::Cortada(8));
    }

    #[test]
    fn restaurar_un_respaldo_renueva_el_testigo() {
        let e = Equipo::nuevo();
        let respaldo = respaldo::crear(&e.entrar(), &e.de("usb"), 3).unwrap();
        e.verificar();
        fs::remove_dir_all(e.datos()).unwrap();
        let b = respaldo::restaurar(&respaldo, &e.datos(), Entrada::Clave(CLAVE), &e.llavero).unwrap();
        b.atestiguar(&e.llavero);
        assert_eq!(b.verificar_bitacora().unwrap(), Estado::Integra(9));
        let ultimos = b.eventos(&Filtro { grupo: "respaldo", ..Filtro::default() }, 1).unwrap();
        assert_eq!((ultimos[0].accion.as_str(), ultimos[0].datos.as_str()), ("respaldo.restaurar", "{}"));
        drop(b);
        // Y lo que se detectaba se sigue detectando.
        e.guardar_carpeta("restaurada");
        e.verificar();
        e.regresar_carpeta("restaurada");
        assert!(matches!(e.verificar(), Estado::Cortada(_)));
    }

    #[test]
    fn restaurar_sin_llavero_no_es_una_falsa_alarma_cuando_vuelve() {
        let e = Equipo::nuevo();
        let respaldo = respaldo::crear(&e.entrar(), &e.de("usb"), 3).unwrap();
        e.verificar();
        fs::remove_dir_all(e.datos()).unwrap();
        e.llavero.escribe.set(false);
        let kit = Entrada::Kit(&KIT);
        drop(respaldo::restaurar(&respaldo, &e.datos(), kit, &e.llavero).unwrap());
        e.llavero.escribe.set(true);
        assert!(matches!(e.verificar(), Estado::SinTestigo(_)));
        // Ya se renovó: de aquí en adelante sí cuenta.
        e.guardar_carpeta("restaurada");
        assert!(matches!(e.verificar(), Estado::Integra(_)));
        e.regresar_carpeta("restaurada");
        assert!(matches!(e.verificar(), Estado::Cortada(_)));
    }

    #[test]
    fn el_apunte_no_dice_de_quien_es() {
        let e = Equipo::nuevo();
        let uid: String = e.entrar().con.query_row("SELECT uid FROM cuenta", [], |f| f.get(0)).unwrap();
        let (nombre, renglon) = (e.llavero.nombre().unwrap(), e.llavero.renglon().unwrap());
        assert!(nombre.len() == 32 && nombre.bytes().all(|b| b.is_ascii_hexdigit()), "{nombre}");
        assert!(renglon.bytes().all(|b| b.is_ascii_hexdigit() || b" \n".contains(&b)), "{renglon}");
        assert!(![&nombre, &renglon].iter().any(|t| t.contains(&uid.replace('-', "")) || t.contains(&uid)));
        assert_ne!(Some(nombre), Equipo::nuevo().llavero.nombre(), "cada cuenta tiene el suyo");
    }

    #[test]
    fn sin_preguntarle_a_nadie_la_bitacora_se_verifica_igual() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(crear(dir.path()).unwrap().verificar_bitacora().unwrap(), Estado::Integra(2));
    }
}
