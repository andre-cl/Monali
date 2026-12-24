//! Lo clínico: la lista de pacientes, su ficha, sus expedientes y las secciones.

use std::path::Path;
use std::rc::Rc;

use jiff::civil::Date;
use jiff::tz::TimeZone;
use monali_nucleo::base::Boveda;
use monali_nucleo::bitacora::Accion;
use monali_nucleo::cie::{Catalogo, Diagnostico};
use monali_nucleo::pacientes::{Alta, Paciente};
use monali_nucleo::pais::mx;
use monali_nucleo::secciones::{Contenido, Seccion};
use monali_nucleo::{Error, Resultado, llaves};
use slint::{ComponentHandle, ModelRc, SharedString};

use crate::citas::agenda_a_medias;
use crate::cuenta::hora;
use crate::plantillas::plantilla_a_medias;
use crate::{
    Acciones, App, CampoPlantilla, Confirmar, Datos, Ficha, Fila, Pantalla, Pestana, Pregunta, Sesion,
    Textos, VistaAgenda, VistaNotas, VistaPlantillas, modelo,
};

/// En el orden de `Textos.sexos`.
const SEXOS: [&str; 4] = ["", "F", "M", "X"];
/// Cuántas claves del catálogo se muestran al buscar.
const HALLADOS: usize = 50;

/// A dónde se iba cuando hubo que preguntar por los cambios sin guardar.
pub enum Salida {
    Ir(Pantalla),
    Paciente(String),
    Agenda(VistaAgenda),
    Cita(String),
    Pago(String),
    Finanzas,
    Cerrar,
}

/// La ficha que se está escribiendo dice algo distinto de lo guardado.
pub fn ficha_a_medias(datos: &Datos) -> bool {
    datos.get_pantalla() == Pantalla::Formulario && datos.get_borrador() != datos.get_ficha()
}

pub fn fila(p: &Paciente) -> Fila {
    Fila {
        uid: (&p.uid).into(),
        nombre: p.nombre().into(),
        detalle: (&p.telefono).into(),
        numero: p.archivado.is_some().into(),
        alerta: false,
    }
}

fn dia(milisegundos: i64, zona: &TimeZone) -> SharedString {
    hora(milisegundos, zona).split(' ').next().unwrap_or_default().into()
}

fn ficha(p: &Paciente) -> Ficha {
    Ficha {
        nombres: (&p.nombres).into(),
        apellidos: (&p.apellidos).into(),
        nacimiento: p.fecha_nacimiento.map(|f| f.strftime("%d/%m/%Y").to_string()).unwrap_or_default().into(),
        sexo: SEXOS.iter().position(|s| *s == p.sexo).unwrap_or(0) as i32,
        telefono: (&p.telefono).into(),
        email: (&p.email).into(),
        domicilio: (&p.domicilio).into(),
        liga: (&p.liga).into(),
        curp: p.pais.clave().into(),
    }
}

fn paciente(uid: String, f: &Ficha) -> Resultado<Paciente> {
    let nacimiento = f.nacimiento.trim();
    let fecha = |t| Date::strptime("%d/%m/%Y", t).map_err(|_| Error::Dato("fecha"));
    Ok(Paciente {
        uid,
        nombres: (&f.nombres).into(),
        apellidos: (&f.apellidos).into(),
        fecha_nacimiento: if nacimiento.is_empty() { None } else { Some(fecha(nacimiento)?) },
        sexo: SEXOS.get(f.sexo as usize).copied().unwrap_or("").into(),
        telefono: (&f.telefono).into(),
        email: (&f.email).into(),
        domicilio: (&f.domicilio).into(),
        liga: (&f.liga).into(),
        pais: mx::Ficha { curp: (&f.curp).into() },
        ..Paciente::default()
    })
}

fn de_la_pestana(p: Pestana) -> Option<Seccion> {
    match p {
        Pestana::Notas | Pestana::Adjuntos | Pestana::Tareas => None,
        Pestana::Historia => Some(Seccion::Historia),
        Pestana::Diagnosticos => Some(Seccion::Diagnosticos),
        Pestana::Medicacion => Some(Seccion::Medicacion),
        Pestana::Contactos => Some(Seccion::Contactos),
        Pestana::Siguiente => Some(Seccion::Siguiente),
    }
}

/// Los diagnósticos, uno por renglón, y luego el texto.
fn para_leer(c: &Contenido) -> String {
    let mut out: Vec<String> =
        c.diagnosticos.iter().map(|d| format!("{} {}", d.codigo, d.descripcion)).collect();
    if !out.is_empty() && !c.texto.is_empty() {
        out.push(String::new());
    }
    if !c.texto.is_empty() {
        out.push(c.texto.clone());
    }
    out.join("\n")
}

/// Renglones que se eligen por su lugar: dos catálogos pueden usar la misma clave.
fn claves<'a>(lista: impl IntoIterator<Item = &'a Diagnostico>) -> ModelRc<Fila> {
    let filas = lista.into_iter().enumerate().map(|(i, d)| Fila {
        uid: i.to_string().into(),
        nombre: format!("{} {}", d.codigo, d.descripcion).into(),
        ..Fila::default()
    });
    modelo(filas.collect())
}

impl Sesion {
    pub fn nombre_de(&self, uid: &str) -> String {
        self.pacientes.iter().find(|p| p.uid == uid).map(Paciente::nombre).unwrap_or_default()
    }

    /// Vuelve a leer la lista y a quien está abierto.
    fn releer(&mut self) -> Resultado<()> {
        self.pacientes = self.boveda.pacientes()?;
        let abierto = self.actual.take();
        self.actual = abierto.and_then(|a| self.pacientes.iter().find(|p| p.uid == a.uid).cloned());
        Ok(())
    }

    /// Lo que se está escribiendo en la sección abierta.
    fn escrito(&self, datos: &Datos) -> Contenido {
        Contenido { texto: datos.get_texto().into(), diagnosticos: self.agregados.clone() }
    }

    fn mostrar_ficha(&self, datos: &Datos) -> Resultado<()> {
        let Some(p) = &self.actual else { return Ok(()) };
        datos.set_paciente((&p.uid).into());
        datos.set_nombre(p.nombre().into());
        datos.set_alta(dia(p.alta, &self.boveda.perfil()?.zona()));
        datos.set_archivado(p.archivado.is_some());
        datos.set_ficha(ficha(p));
        Ok(())
    }

    /// La versión más nueva de la sección abierta y la lista de las demás.
    fn mostrar_seccion(&self, datos: &Datos) -> Resultado<()> {
        let (Some(e), Some(s)) = (&self.expediente, de_la_pestana(datos.get_pestana())) else {
            return Ok(());
        };
        let zona = self.boveda.perfil()?.zona();
        let versiones = self.boveda.versiones(&e.uid, s)?;
        let nombres = versiones.iter().map(|(n, fecha)| format!("{n} · {}", hora(*fecha, &zona)).into());
        datos.set_versiones(modelo(nombres.collect::<Vec<SharedString>>()));
        datos.set_version(0);
        datos.set_leido(self.secciones.get(&s).map(|v| para_leer(&v.contenido)).unwrap_or_default().into());
        datos.set_editando(false);
        datos.set_texto("".into());
        Ok(())
    }

    fn mostrar_familia(&self, datos: &Datos) {
        let actual = self.actual.as_ref().map_or("", |p| &p.uid);
        let elegido = |p: &&Paciente| self.elegidos.contains(&p.uid);
        let puede = |p: &&Paciente| {
            p.uid != actual && p.archivado.is_none() && !elegido(p) && p.coincide(&self.buscado)
        };
        datos.set_candidatos(modelo(self.pacientes.iter().filter(puede).map(fila).collect()));
        datos.set_elegidos(modelo(self.pacientes.iter().filter(elegido).map(fila).collect()));
    }

    fn mostrar_cie(&mut self, datos: &Datos) -> Resultado<()> {
        let catalogo = if datos.get_catalogo() == 0 {
            Catalogo::cie11()
        } else {
            if self.cie10.is_none() {
                self.cie10 = Some(self.boveda.cie10()?);
            }
            self.cie10.as_ref().unwrap_or(Catalogo::cie11())
        };
        let vacia = self.buscado.trim().is_empty();
        let limite = if vacia { 0 } else { HALLADOS };
        self.hallados = catalogo.buscar(&self.buscado, limite).into_iter().cloned().collect();
        datos.set_claves(catalogo.total() as i32);
        datos.set_hallados(claves(&self.hallados));
        Ok(())
    }
}

impl App {
    pub fn listar(&self, buscado: &str) {
        self.con(|datos, s| {
            let archivados = datos.get_archivados();
            let filas =
                s.pacientes.iter().filter(|p| p.archivado.is_some() == archivados && p.coincide(buscado));
            datos.set_pacientes(modelo(filas.map(fila).collect()));
            datos.set_total(s.pacientes.len() as i32);
            Ok(())
        });
    }

    /// La lista completa. Queda en la bitácora una vez, no con cada letra que se busca.
    pub fn ver_lista(&self) {
        self.listar("");
        self.con(|datos, s| {
            datos.set_pantalla(Pantalla::Pacientes);
            s.boveda.registrar(Accion::PacienteListar, "", &[])
        });
    }

    /// Guarda la sección que se está escribiendo, si dice algo distinto.
    pub fn guardar_seccion_abierta(datos: &Datos, s: &mut Sesion) -> Resultado<bool> {
        let seccion = de_la_pestana(datos.get_pestana()).filter(|_| datos.get_editando());
        let (Some(e), Some(seccion)) = (&s.expediente, seccion) else { return Ok(false) };
        let nuevo = s.escrito(datos);
        let cambio = s.secciones.get(&seccion).map_or(&Contenido::default(), |v| &v.contenido) != &nuevo;
        if cambio {
            let version = s.boveda.guardar_seccion(&e.uid, seccion, &nuevo)?;
            s.secciones.insert(seccion, version);
        } else {
            s.boveda.quitar_borrador(&e.uid, seccion)?;
        }
        s.pendiente = false;
        datos.set_guardado(true);
        datos.set_editando(false);
        Ok(cambio)
    }

    /// Aparta lo que se lleva escrito en la sección abierta, sin crear una versión.
    pub fn apartar_seccion(&self) -> bool {
        self.con(|datos, s| {
            let seccion = de_la_pestana(datos.get_pestana()).filter(|_| s.pendiente && datos.get_editando());
            if let (Some(e), Some(seccion)) = (&s.expediente, seccion) {
                s.boveda.guardar_borrador(&e.uid, seccion, &s.escrito(datos))?;
            }
            s.pendiente = false;
            datos.set_guardado(true);
            Ok(())
        })
    }

    /// `false` si hay una ficha, una plantilla o algo de la agenda a medias: la ventana pregunta qué hacer con ella.
    pub fn puede_salir(&self, a: Salida) -> bool {
        let mut puede = true;
        self.con(|datos, s| {
            if ficha_a_medias(datos) || plantilla_a_medias(datos) || agenda_a_medias(datos) {
                puede = false;
                s.salida = Some(a);
                datos.set_descartar(true);
            }
            Ok(())
        });
        puede
    }

    fn descartar(&self) {
        let mut salida = None;
        self.con(|datos, s| {
            salida = s.salida.take();
            datos.set_borrador(datos.get_ficha());
            datos.set_plantilla_tocada(false);
            datos.set_agenda_tocada(false);
            datos.set_descartar(false);
            Ok(())
        });
        match salida {
            Some(Salida::Ir(pantalla)) => self.ir(pantalla),
            Some(Salida::Paciente(uid)) => self.ver_paciente(&uid),
            Some(Salida::Agenda(vista)) => self.ver_agenda(vista),
            Some(Salida::Cita(uid)) => self.abrir_cita(&uid),
            Some(Salida::Pago(uid)) => self.ver_pago(&uid),
            Some(Salida::Finanzas) => self.ver_finanzas(),
            Some(Salida::Cerrar) => {
                // Solo falla si la ventana ya no existe.
                let _ = self.ventana.upgrade().map(|v| v.hide());
            }
            None => {}
        }
    }

    pub fn ver_paciente(&self, uid: &str) {
        if !self.puede_salir(Salida::Paciente(uid.into())) || !self.guardar() {
            return;
        }
        self.con(|datos, s| {
            let expedientes = s.boveda.ver_paciente(uid)?;
            s.actual = s.pacientes.iter().find(|p| p.uid == uid).cloned();
            s.expediente = None;
            s.mostrar_ficha(datos)?;
            let zona = s.boveda.perfil()?.zona();
            let filas = expedientes.iter().map(|e| {
                let otros = e.pacientes.iter().filter(|p| *p != uid).map(|p| s.nombre_de(p));
                Fila {
                    uid: (&e.uid).into(),
                    nombre: otros.collect::<Vec<_>>().join(", ").into(),
                    detalle: dia(e.creado, &zona),
                    numero: e.notas as i32,
                    alerta: e.alerta,
                }
            });
            datos.set_expedientes(modelo(filas.collect()));
            datos.set_tiene_individual(expedientes.iter().any(|e| e.pacientes.len() == 1));
            datos.set_parecidos(ModelRc::default());
            datos.set_aviso("".into());
            datos.set_pantalla(Pantalla::Ficha);
            Ok(())
        });
    }

    pub fn nuevo_paciente(&self) {
        self.con(|datos, s| {
            s.actual = None;
            datos.set_paciente("".into());
            datos.set_ficha(Ficha::default());
            datos.set_borrador(Ficha::default());
            datos.set_parecidos(ModelRc::default());
            datos.set_aviso("".into());
            datos.set_pantalla(Pantalla::Formulario);
            Ok(())
        });
    }

    pub fn editar_paciente(&self) {
        self.con(|datos, _| {
            datos.set_borrador(datos.get_ficha());
            datos.set_parecidos(ModelRc::default());
            datos.set_aviso("".into());
            datos.set_pantalla(Pantalla::Formulario);
            Ok(())
        });
    }

    pub fn guardar_paciente(&self, aunque_se_parezca: bool) {
        let mut hecho = None;
        self.con(|datos, s| {
            let f = &datos.get_borrador();
            if let Some(p) = &s.actual {
                hecho = Some((s.boveda.guardar_paciente(&paciente(p.uid.clone(), f)?)?.uid, "ficha"));
            } else {
                match s.boveda.dar_de_alta(&paciente(llaves::uid(), f)?, aunque_se_parezca)? {
                    Alta::Hecha(p) => hecho = Some((p.uid, "paciente")),
                    Alta::Parecidos(v) => {
                        datos.set_parecidos(modelo(v.iter().map(fila).collect()));
                        return Ok(());
                    }
                }
            }
            datos.set_ficha(f.clone()); // ya no hay nada sin guardar
            s.releer()
        });
        if let Some((uid, aviso)) = hecho {
            self.ver_paciente(&uid);
            self.avisar(aviso);
        }
    }

    pub fn archivar(&self, archivar: bool) {
        let bien = self.con(|datos, s| {
            let Some(p) = &s.actual else { return Ok(()) };
            s.boveda.archivar(&p.uid, archivar)?;
            s.releer()?;
            s.mostrar_ficha(datos)
        });
        if bien {
            self.avisar(if archivar { "archivado" } else { "activo" });
        }
    }

    pub fn bloquear_paciente(&self, motivo: &str) {
        let bien = self.con(|datos, s| {
            let Some(p) = &s.actual else { return Ok(()) };
            s.boveda.bloquear_paciente(&p.uid, motivo)?;
            s.releer()?;
            // Ni en la memoria de la ventana.
            datos.set_paciente("".into());
            datos.set_nombre("".into());
            datos.set_ficha(Ficha::default());
            datos.set_expedientes(ModelRc::default());
            Ok(())
        });
        if bien {
            self.ver_lista();
            self.avisar("bloqueado");
        }
    }

    pub fn ver_familia(&self) {
        self.con(|datos, s| {
            s.elegidos.clear();
            s.buscado.clear();
            s.mostrar_familia(datos);
            datos.set_aviso("".into());
            datos.set_pantalla(Pantalla::Familia);
            Ok(())
        });
    }

    pub fn candidatos(&self, buscado: &str) {
        self.con(|datos, s| {
            s.buscado = buscado.into();
            s.mostrar_familia(datos);
            Ok(())
        });
    }

    pub fn elegir(&self, uid: &str) {
        self.con(|datos, s| {
            match s.elegidos.iter().position(|e| e == uid) {
                Some(i) => drop(s.elegidos.remove(i)),
                None => s.elegidos.push(uid.into()),
            }
            s.mostrar_familia(datos);
            Ok(())
        });
    }

    pub fn abrir_expediente(&self, con_elegidos: bool) {
        let mut nuevo = None;
        self.con(|_, s| {
            let Some(p) = &s.actual else { return Ok(()) };
            let mut pacientes = vec![p.uid.as_str()];
            if con_elegidos {
                pacientes.extend(s.elegidos.iter().map(String::as_str));
            }
            nuevo = Some(s.boveda.nuevo_expediente(&pacientes)?);
            Ok(())
        });
        if let Some(uid) = nuevo {
            self.ver_expediente(&uid);
            self.avisar("expediente");
        }
    }

    pub fn ver_expediente(&self, uid: &str) {
        if !self.guardar() {
            return;
        }
        let bien = self.con(|datos, s| {
            let (expediente, secciones) = s.boveda.ver_expediente(uid)?;
            let nombres: Vec<_> = expediente.pacientes.iter().map(|p| s.nombre_de(p)).collect();
            datos.set_de_quien(nombres.join(", ").into());
            datos.set_tarea_nueva("".into());
            datos.set_tarea_fecha("".into());
            (s.expediente, s.secciones) = (Some(expediente), secciones);
            Ok(())
        });
        if bien {
            self.ver_pestana(Pestana::Notas);
            self.con(|datos, _| {
                datos.set_pantalla(Pantalla::Expediente);
                Ok(())
            });
        }
    }

    pub fn ver_pestana(&self, pestana: Pestana) {
        if !self.guardar() {
            return;
        }
        let mut a_medias = false;
        self.con(|datos, s| {
            let Some(e) = &s.expediente else { return Ok(()) };
            if let Some(seccion) = de_la_pestana(pestana) {
                a_medias = s.boveda.borrador(&e.uid, seccion)?.is_some();
            }
            s.cerrar_nota(datos);
            datos.set_aviso("".into());
            datos.set_pestana(pestana);
            s.mostrar_seccion(datos)
        });
        match pestana {
            Pestana::Notas => self.ver_notas(),
            Pestana::Adjuntos => self.ver_adjuntos(),
            Pestana::Tareas => self.ver_tareas(),
            _ if a_medias => self.editar_seccion(),
            _ => {}
        }
    }

    pub fn ver_version(&self, lugar: i32) {
        self.con(|datos, s| {
            let (Some(e), Some(seccion)) = (&s.expediente, de_la_pestana(datos.get_pestana())) else {
                return Ok(());
            };
            let Some((numero, _)) = s.boveda.versiones(&e.uid, seccion)?.get(lugar as usize).copied() else {
                return Ok(());
            };
            let version = s.boveda.version(&e.uid, seccion, numero)?;
            datos.set_leido(para_leer(&version.contenido).into());
            datos.set_aviso("".into());
            Ok(())
        });
    }

    /// Siempre se parte de la versión más nueva, aunque se esté viendo otra; o de lo que quedó a medias si el
    /// programa se cerró de golpe.
    pub fn editar_seccion(&self) {
        self.con(|datos, s| {
            let Some(seccion) = de_la_pestana(datos.get_pestana()) else { return Ok(()) };
            let Some(e) = &s.expediente else { return Ok(()) };
            let a_medias = s.boveda.borrador(&e.uid, seccion)?;
            let aviso = if a_medias.is_some() { "recuperado" } else { "" };
            let guardado = || s.secciones.get(&seccion).map(|v| v.contenido.clone());
            let actual = a_medias.or_else(guardado).unwrap_or_default();
            datos.set_texto(actual.texto.into());
            datos.set_agregados(claves(&actual.diagnosticos));
            s.agregados = actual.diagnosticos;
            s.buscado.clear();
            datos.set_catalogo(0);
            datos.set_aviso(aviso.into());
            datos.set_editando(true);
            if seccion == Seccion::Diagnosticos { s.mostrar_cie(datos) } else { Ok(()) }
        });
    }

    pub fn guardar_seccion(&self) {
        let mut cambio = false;
        let bien = self.con(|datos, s| {
            cambio = Self::guardar_seccion_abierta(datos, s)?;
            s.mostrar_seccion(datos)
        });
        if bien {
            self.avisar(if cambio { "seccion" } else { "sin_cambios" });
        }
    }

    pub fn cancelar_seccion(&self) {
        self.con(|datos, s| {
            if let (Some(e), Some(seccion)) = (&s.expediente, de_la_pestana(datos.get_pestana())) {
                s.boveda.quitar_borrador(&e.uid, seccion)?;
            }
            s.pendiente = false;
            datos.set_guardado(true);
            datos.set_aviso("".into());
            s.mostrar_seccion(datos)
        });
    }

    pub fn buscar_cie(&self, buscado: &str) {
        self.con(|datos, s| {
            s.buscado = buscado.into();
            s.mostrar_cie(datos)
        });
    }

    pub fn agregar(&self, lugar: &str) {
        self.con(|datos, s| {
            let elegido = lugar.parse().ok().and_then(|i: usize| s.hallados.get(i));
            if let Some(d) = elegido.filter(|d| !s.agregados.contains(d)) {
                s.agregados.push(d.clone());
                datos.set_agregados(claves(&s.agregados));
                s.pendiente = true;
                datos.set_guardado(false);
            }
            Ok(())
        });
    }

    pub fn quitar(&self, lugar: &str) {
        self.con(|datos, s| {
            if let Some(i) = lugar.parse().ok().filter(|i| *i < s.agregados.len()) {
                s.agregados.remove(i);
                datos.set_agregados(claves(&s.agregados));
                s.pendiente = true;
                datos.set_guardado(false);
            }
            Ok(())
        });
    }

    fn elegir_cie(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let ruta = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_title(v.global::<Textos>().get_elige_cie())
            .add_filter("CSV", &["csv"])
            .pick_file();
        self.actividad();
        if let Some(ruta) = ruta {
            self.importar_cie(&ruta);
        }
    }

    pub fn importar_cie(&self, ruta: &Path) {
        let bien = self.con(|datos, s| {
            let total = s.boveda.importar_cie10(&std::fs::read(ruta)?)?;
            s.cie10 = None;
            datos.set_numero(total as i32);
            s.mostrar_cie(datos)
        });
        self.actividad();
        if bien {
            self.avisar("cie10");
        }
    }

    /// Quita de la ventana todo lo de los pacientes.
    pub fn vaciar_expedientes(&self) {
        let Some(v) = self.ventana.upgrade() else { return };
        let datos = v.global::<Datos>();
        for renglones in [
            Datos::set_pacientes,
            Datos::set_parecidos,
            Datos::set_expedientes,
            Datos::set_elegidos,
            Datos::set_candidatos,
            Datos::set_agregados,
            Datos::set_hallados,
            Datos::set_notas,
            Datos::set_campos,
            Datos::set_plantillas,
            Datos::set_plantilla_campos,
            Datos::set_adjuntos,
            Datos::set_tareas,
        ] {
            renglones(&datos, ModelRc::default());
        }
        for texto in [
            Datos::set_paciente,
            Datos::set_nombre,
            Datos::set_alta,
            Datos::set_de_quien,
            Datos::set_leido,
            Datos::set_texto,
            Datos::set_nota,
            Datos::set_escrito,
            Datos::set_respuesta,
            Datos::set_anexo,
            Datos::set_alerta_de,
            Datos::set_nota_titulo,
            Datos::set_nota_fecha,
            Datos::set_guardado_a,
            Datos::set_plantilla_nombre,
            Datos::set_plantilla_descripcion,
            Datos::set_tarea_nueva,
            Datos::set_tarea_fecha,
        ] {
            texto(&datos, "".into());
        }
        datos.set_ficha(Ficha::default());
        datos.set_borrador(Ficha::default());
        datos.set_adjunto(Fila::default());
        datos.set_tarea(Fila::default());
        datos.set_pregunta(Pregunta::default());
        datos.set_opciones(ModelRc::default());
        datos.set_vista_notas(VistaNotas::Lista);
        datos.set_confirmar(Confirmar::Nada);
        datos.set_solo_lectura(false);
        datos.set_anexando(false);
        datos.set_guardado(true);
        datos.set_vista_plantillas(VistaPlantillas::Lista);
        datos.set_molde(CampoPlantilla::default());
        datos.set_alertas(ModelRc::default());
        datos.set_plantilla_tocada(false);
        datos.set_descartar(false);
        datos.set_total(0);
        datos.set_archivados(false);
        datos.set_versiones(ModelRc::default());
        datos.set_editando(false);
        datos.set_pestana(Pestana::Notas);
        Self::vaciar_agenda(&datos);
        datos.set_tramos(ModelRc::default());
        datos.set_seleccion(ModelRc::default());
        *self.lienzo.borrow_mut() = crate::Lienzo::nuevo();
    }
}

/// Una sesión recién abierta, con la lista ya en la memoria.
pub fn sesion(boveda: Boveda) -> Resultado<Sesion> {
    let hoy = monali_nucleo::agenda::hoy(&boveda.perfil()?.zona());
    Ok(Sesion {
        pacientes: boveda.pacientes()?,
        boveda,
        actual: None,
        expediente: None,
        secciones: Default::default(),
        elegidos: vec![],
        buscado: String::new(),
        agregados: vec![],
        hallados: vec![],
        cie10: None,
        notas: vec![],
        tareas: vec![],
        nota: None,
        leida: None,
        vista: None,
        molde: None,
        pendiente: false,
        tocado: false,
        editor: None,
        salida: None,
        dia: hoy,
        periodo: (hoy.first_of_month(), hoy.last_of_month()),
        gastos: vec![],
        calendario: VistaAgenda::Semana,
        tipos: vec![],
        consultorios: vec![],
        salas: vec![],
    })
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_buscar, |app, texto| app.listar(&texto));
    al!(on_paciente, |app, uid| app.ver_paciente(&uid));
    al!(on_nuevo_paciente, |app| app.nuevo_paciente());
    al!(on_editar_paciente, |app| app.editar_paciente());
    al!(on_guardar_paciente, |app, aunque| app.guardar_paciente(aunque));
    al!(on_corregir_paciente, |app| {
        app.con(|datos, _| {
            datos.set_parecidos(ModelRc::default());
            Ok(())
        });
    });
    al!(on_seguir_escribiendo, |app| {
        app.con(|datos, s| {
            s.salida = None;
            datos.set_descartar(false);
            Ok(())
        });
    });
    al!(on_descartar, |app| app.descartar());
    al!(on_archivar, |app, archivar| app.archivar(archivar));
    al!(on_bloquear_paciente, |app, motivo| app.bloquear_paciente(&motivo));
    al!(on_familia, |app| app.ver_familia());
    al!(on_candidatos, |app, texto| app.candidatos(&texto));
    al!(on_elegir, |app, uid| app.elegir(&uid));
    al!(on_abrir_expediente, |app, con_elegidos| app.abrir_expediente(con_elegidos));
    al!(on_expediente, |app, uid| app.ver_expediente(&uid));
    al!(on_pestana, |app, pestana| app.ver_pestana(pestana));
    al!(on_version, |app, lugar| app.ver_version(lugar));
    al!(on_editar_seccion, |app| app.editar_seccion());
    al!(on_cancelar_seccion, |app| app.cancelar_seccion());
    al!(on_guardar_seccion, |app| app.guardar_seccion());
    al!(on_buscar_cie, |app, texto| app.buscar_cie(&texto));
    al!(on_agregar, |app, lugar| app.agregar(&lugar));
    al!(on_quitar, |app, lugar| app.quitar(&lugar));
    al!(on_importar_cie, |app| app.elegir_cie());
}
