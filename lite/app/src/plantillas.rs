//! Las plantillas de nota: consultarlas, copiarlas y hacer las propias.

use std::rc::Rc;

use monali_nucleo::editor::{Doc, Editor};
use monali_nucleo::plantilla::{Alerta, Campo, Opcion, Plantilla, Tipo, en_idioma};
use monali_nucleo::plantillas::Version;
use monali_nucleo::{Error, Resultado};
use serde_json::{Map, Number, Value};
use slint::{ModelRc, SharedString};

use crate::{Acciones, App, CampoPlantilla, Datos, Fila, Pantalla, Sesion, Textos, VistaPlantillas, modelo};

/// En el orden de `Textos.tipos`.
const TIPOS: [Tipo; 7] = [
    Tipo::TextoEnriquecido,
    Tipo::TextoCorto,
    Tipo::Escala,
    Tipo::SiNo,
    Tipo::Seleccion,
    Tipo::Fecha,
    Tipo::Numero,
];

/// La plantilla propia que se está escribiendo. Cada campo lleva también cómo estaba guardado.
pub struct Molde {
    uid: Option<String>,
    campos: Vec<(CampoPlantilla, Campo)>,
    lugar: usize,
}

/// Hay una plantilla con cambios sin guardar.
pub fn plantilla_a_medias(datos: &Datos<'_>) -> bool {
    datos.get_pantalla() == Pantalla::Plantillas
        && datos.get_vista_plantillas() == VistaPlantillas::Editar
        && datos.get_plantilla_tocada()
}

/// `c1`, `o1`…: el primero que no esté usado.
fn libre<'a>(letra: char, usados: impl Iterator<Item = &'a str> + Clone) -> String {
    let mut ids = (1..).map(|n| format!("{letra}{n}"));
    ids.find(|id| !usados.clone().any(|u| u == id)).unwrap_or_default()
}

fn nuevo_campo(id: String) -> Campo {
    Campo {
        id,
        tipo: Tipo::TextoEnriquecido,
        etiqueta: "".into(),
        obligatorio: None,
        opciones: None,
        min: None,
        max: None,
        alerta: None,
        extra: Map::new(),
    }
}

fn para_editar(c: &Campo, idioma: &str) -> CampoPlantilla {
    let numero = |n: Option<String>| SharedString::from(n.unwrap_or_default());
    let opciones = c.opciones.iter().flatten();
    let igual = c.alerta.as_ref().and_then(|a| a.igual.as_ref());
    let alerta = match igual {
        Some(Value::Bool(si)) => {
            if *si {
                1
            } else {
                2
            }
        }
        Some(v) => opciones.clone().position(|o| *v == *o.valor).map_or(0, |i| i as i32 + 1),
        None => 0,
    };
    let limite = |de: fn(&Alerta) -> &Option<Number>| {
        numero(c.alerta.as_ref().and_then(|a| de(a).as_ref()).map(Number::to_string))
    };
    CampoPlantilla {
        etiqueta: en_idioma(&c.etiqueta, idioma).into(),
        ayuda: en_idioma(c.ayuda(), idioma).into(),
        tipo: TIPOS.iter().position(|t| *t == c.tipo).unwrap_or(0) as i32,
        obligatorio: c.obligatorio == Some(true),
        min: numero(c.min.map(|n| n.to_string())),
        max: numero(c.max.map(|n| n.to_string())),
        opciones: opciones.map(|o| en_idioma(&o.etiqueta, idioma)).collect::<Vec<_>>().join("\n").into(),
        alerta,
        al_menos: limite(|a| &a.al_menos),
        a_lo_mas: limite(|a| &a.a_lo_mas),
    }
}

/// Un renglón por opción. La que ya estaba conserva su valor.
fn opciones(texto: &str, antes: &Campo, idioma: &str) -> Vec<Opcion> {
    let antes = antes.opciones.as_deref().unwrap_or_default();
    let mut todas: Vec<Opcion> = vec![];
    for etiqueta in texto.lines().map(str::trim).filter(|t| !t.is_empty()) {
        let conocidas = || todas.iter().chain(antes);
        let igual = conocidas().find(|o| en_idioma(&o.etiqueta, idioma) == etiqueta);
        let valor = igual.map(|o| o.valor.clone());
        let valor = valor.unwrap_or_else(|| libre('o', conocidas().map(|o| o.valor.as_str())));
        todas.push(Opcion { valor, etiqueta: etiqueta.into(), extra: Map::new() });
    }
    todas
}

/// Lo escrito, como lo guarda el núcleo, que revisa lo demás. `lugar` cuenta desde 1.
fn para_guardar(m: &CampoPlantilla, antes: &Campo, idioma: &str, lugar: u32) -> Resultado<Campo> {
    let no_es = || Error::Plantilla("plantilla_numero", lugar);
    let entero = |t: &str| t.trim().parse::<i64>().map(Some).map_err(|_| no_es());
    let limite = |t: &str| match t.trim() {
        "" => Ok(None),
        t => match t.parse::<i64>() {
            Ok(n) => Ok(Some(n.into())),
            Err(_) => t.parse().ok().and_then(Number::from_f64).map(Some).ok_or_else(no_es),
        },
    };
    let mut c = nuevo_campo(antes.id.clone());
    c.tipo = TIPOS.get(m.tipo as usize).copied().unwrap_or(Tipo::TextoEnriquecido);
    c.etiqueta = m.etiqueta.trim().into();
    c.obligatorio = m.obligatorio.then_some(true);
    c.extra.clone_from(&antes.extra);
    c.extra.remove("ayuda");
    if !m.ayuda.trim().is_empty() {
        c.extra.insert("ayuda".into(), m.ayuda.trim().into());
    }
    let igual = |v: Value| Alerta { igual: Some(v), al_menos: None, a_lo_mas: None, extra: Map::new() };
    match c.tipo {
        Tipo::SiNo => c.alerta = (m.alerta > 0).then(|| igual((m.alerta == 1).into())),
        Tipo::Seleccion => {
            let todas = opciones(&m.opciones, antes, idioma);
            let elegida = usize::try_from(m.alerta - 1).ok().and_then(|i| todas.get(i));
            c.alerta = elegida.map(|o| igual(o.valor.clone().into()));
            c.opciones = Some(todas);
        }
        Tipo::Escala | Tipo::Numero => {
            if c.tipo == Tipo::Escala {
                (c.min, c.max) = (entero(&m.min)?, entero(&m.max)?);
            } else if antes.tipo == Tipo::Numero {
                (c.min, c.max) = (antes.min, antes.max);
            }
            let (al_menos, a_lo_mas) = (limite(&m.al_menos)?, limite(&m.a_lo_mas)?);
            if al_menos.is_some() || a_lo_mas.is_some() {
                c.alerta = Some(Alerta { igual: None, al_menos, a_lo_mas, extra: Map::new() });
            }
        }
        Tipo::TextoEnriquecido | Tipo::TextoCorto | Tipo::Fecha => {}
    }
    Ok(c)
}

/// Lo que se lee de un campo, en Markdown: qué se contesta y cuándo es una alerta.
fn describir(t: &Textos<'_>, c: &Campo, idioma: &str) -> String {
    use slint::Model;
    let tipo = TIPOS.iter().position(|x| *x == c.tipo).and_then(|i| t.get_tipos().row_data(i));
    let mut partes = vec![tipo.unwrap_or_default().to_string()];
    if let Some((min, max)) = c.min.zip(c.max) {
        partes.push(format!("{min}–{max}"));
    }
    if c.obligatorio == Some(true) {
        partes.push(t.get_obligatorio().into());
    }
    let literal = |texto: &str| Doc::de_texto(texto).a_markdown();
    let mut out =
        format!("## {}\n\n{}", literal(en_idioma(&c.etiqueta, idioma)), literal(&partes.join(" · ")));
    let mut renglon = |texto: &str| {
        if !texto.is_empty() {
            out.push_str("\n\n");
            out.push_str(&literal(texto));
        }
    };
    renglon(en_idioma(c.ayuda(), idioma));
    let opciones = c.opciones.iter().flatten();
    renglon(&opciones.clone().map(|o| en_idioma(&o.etiqueta, idioma)).collect::<Vec<_>>().join(" / "));
    if let Some(a) = &c.alerta {
        let mut casos = vec![];
        match &a.igual {
            Some(Value::Bool(si)) => casos.push(if *si { t.get_si() } else { t.get_no() }.to_string()),
            Some(v) => {
                casos.extend(
                    opciones.filter(|o| *v == *o.valor).map(|o| en_idioma(&o.etiqueta, idioma).into()),
                );
            }
            None => {}
        }
        casos.extend(a.al_menos.as_ref().map(|n| format!("≥ {n}")));
        casos.extend(a.a_lo_mas.as_ref().map(|n| format!("≤ {n}")));
        renglon(&format!("{}: {}", t.get_alerta(), casos.join(", ")));
    }
    out
}

impl Sesion {
    /// `todas`: también las archivadas, al final. La que se usa por defecto lo dice.
    pub fn mostrar_plantillas(&self, t: &Textos<'_>, datos: &Datos<'_>, todas: bool) -> Resultado<()> {
        let defecto = self.boveda.plantilla_por_defecto()?.uid;
        let mut hay = self.boveda.plantillas()?;
        hay.retain(|v| todas || !v.archivada);
        hay.sort_by_key(|v| v.archivada);
        let filas = hay.iter().map(|v| Fila {
            uid: (&v.uid).into(),
            nombre: en_idioma(&v.plantilla.nombre, &t.get_idioma()).into(),
            detalle: "".into(),
            // Lo traduce `Textos.plantilla`.
            numero: i32::from(v.propia) + 2 * i32::from(v.uid == defecto) + 4 * i32::from(v.archivada),
            alerta: false,
        });
        datos.set_plantillas(modelo(filas.collect()));
        Ok(())
    }

    fn mostrar_plantilla(&mut self, t: &Textos<'_>, datos: &Datos<'_>, v: Version) -> Resultado<()> {
        let idioma = t.get_idioma();
        let p = &v.plantilla;
        let campos = p.campos.iter().map(|c| describir(t, c, &idioma)).collect::<Vec<_>>();
        let descripcion = Doc::de_texto(en_idioma(p.descripcion(), &idioma)).a_markdown();
        let partes = [descripcion].into_iter().filter(|d| !d.is_empty()).chain(campos);
        // Se lee con el mismo editor que una nota.
        self.editor = Editor::de_markdown(&partes.collect::<Vec<_>>().join("\n\n"));
        datos.set_solo_lectura(true);
        datos.set_plantilla_nombre(en_idioma(&p.nombre, &idioma).into());
        datos.set_plantilla_version(v.numero as i32);
        datos.set_plantilla_propia(v.propia);
        datos.set_plantilla_archivada(v.archivada);
        datos.set_plantilla_defecto(self.boveda.plantilla_por_defecto()?.uid == v.uid);
        datos.set_vista_plantillas(VistaPlantillas::Ver);
        self.vista = Some(v);
        Ok(())
    }

    fn nombrar_campos(&self, t: &Textos<'_>, datos: &Datos<'_>) {
        let campos = self.molde.iter().flat_map(|m| &m.campos).enumerate();
        let filas = campos.map(|(i, (c, _))| Fila {
            uid: i.to_string().into(),
            nombre: if c.etiqueta.is_empty() { t.get_sin_nombre() } else { c.etiqueta.clone() },
            ..Fila::default()
        });
        datos.set_plantilla_campos(modelo(filas.collect()));
    }

    fn mostrar_molde(&self, t: &Textos<'_>, datos: &Datos<'_>) {
        self.nombrar_campos(t, datos);
        let Some(m) = &self.molde else { return };
        datos.set_plantilla_campo(m.lugar as i32);
        if let Some((c, _)) = m.campos.get(m.lugar) {
            datos.set_molde(c.clone());
            mostrar_alertas(t, datos);
        }
    }

    /// Pasa a la plantilla lo que está escrito en la ventana.
    fn recoger_molde(&mut self, datos: &Datos<'_>) {
        if let Some(m) = &mut self.molde
            && let Some((c, _)) = m.campos.get_mut(m.lugar)
        {
            *c = datos.get_molde();
        }
    }
}

/// Con qué respuestas puede avisar el campo a la vista.
fn mostrar_alertas(t: &Textos<'_>, datos: &Datos<'_>) {
    let m = datos.get_molde();
    let mut casos = vec![t.get_sin_alerta()];
    match TIPOS.get(m.tipo as usize) {
        Some(Tipo::SiNo) => casos.extend([t.get_si(), t.get_no()]),
        Some(Tipo::Seleccion) => {
            casos.extend(m.opciones.lines().map(str::trim).filter(|o| !o.is_empty()).map(SharedString::from));
        }
        _ => {}
    }
    datos.set_alertas(modelo(casos));
}

impl App {
    pub fn ver_plantillas(&self) {
        self.con_textos(|t, datos, s| {
            s.cerrar_plantilla(datos);
            s.mostrar_plantillas(t, datos, true)?;
            datos.set_pantalla(Pantalla::Plantillas);
            Ok(())
        });
    }

    fn abrir_plantilla(&self, uid: &str) {
        self.con_textos(|t, datos, s| {
            let v = s.boveda.plantillas()?.into_iter().find(|v| v.uid == uid).ok_or(Error::NoEsta)?;
            datos.set_aviso("".into());
            s.mostrar_plantilla(t, datos, v)
        });
        self.editar(|_, _| false);
    }

    /// `copia`: una propia nueva con lo de la que se está viendo. Sin ella, una versión nueva de la misma.
    fn editar_plantilla(&self, copia: bool) {
        self.con_textos(|t, datos, s| {
            let Some(v) = &s.vista else { return Ok(()) };
            let idioma = t.get_idioma();
            let nombre = en_idioma(&v.plantilla.nombre, &idioma);
            datos.set_plantilla_nombre(if copia { t.invoke_copia_de(nombre.into()) } else { nombre.into() });
            datos.set_plantilla_descripcion(en_idioma(v.plantilla.descripcion(), &idioma).into());
            let campos = v.plantilla.campos.iter().map(|c| (para_editar(c, &idioma), c.clone())).collect();
            s.molde = Some(Molde { uid: (!copia).then(|| v.uid.clone()), campos, lugar: 0 });
            empezar_molde(t, datos, s);
            Ok(())
        });
    }

    fn nueva_plantilla(&self) {
        self.con_textos(|t, datos, s| {
            datos.set_plantilla_nombre("".into());
            datos.set_plantilla_descripcion("".into());
            let c = nuevo_campo("c1".into());
            s.molde = Some(Molde { uid: None, campos: vec![(para_editar(&c, ""), c)], lugar: 0 });
            empezar_molde(t, datos, s);
            Ok(())
        });
    }

    fn guardar_plantilla(&self) {
        let mut aviso = "plantilla";
        let bien = self.con_textos(|t, datos, s| {
            s.recoger_molde(datos);
            datos.set_aviso("".into());
            let Some(m) = &s.molde else { return Ok(()) };
            let idioma = t.get_idioma();
            let campos = m.campos.iter().zip(1..).map(|((c, antes), n)| para_guardar(c, antes, &idioma, n));
            let campos = campos.collect::<Resultado<Vec<_>>>()?;
            let mut extra = Map::new();
            let descripcion = datos.get_plantilla_descripcion();
            if !descripcion.trim().is_empty() {
                extra.insert("descripcion".into(), descripcion.trim().into());
            }
            let nombre = datos.get_plantilla_nombre().trim().into();
            let nueva = Plantilla { clave: String::new(), nombre, campos, extra };
            let antes = m.uid.as_ref().and(s.vista.as_ref()).map(|v| v.numero);
            let v = s.boveda.guardar_plantilla(m.uid.as_deref(), nueva)?;
            if antes == Some(v.numero) {
                aviso = "sin_cambios";
            }
            s.cerrar_plantilla(datos);
            s.mostrar_plantilla(t, datos, v)
        });
        if bien {
            self.editar(|_, _| false);
            self.avisar(aviso);
        }
    }

    /// Cambia los campos de la plantilla que se está escribiendo.
    fn mover_molde(&self, f: impl FnOnce(&mut Molde)) {
        self.con_textos(|t, datos, s| {
            s.recoger_molde(datos);
            if let Some(m) = &mut s.molde {
                f(m);
            }
            s.mostrar_molde(t, datos);
            Ok(())
        });
    }

    fn tocar(&self) {
        self.con_textos(|t, datos, s| {
            datos.set_plantilla_tocada(true);
            s.recoger_molde(datos);
            s.nombrar_campos(t, datos);
            Ok(())
        });
    }

    fn cambiar_tipo(&self) {
        self.con_textos(|t, datos, _| {
            let mut m = datos.get_molde();
            m.alerta = 0;
            if TIPOS.get(m.tipo as usize) == Some(&Tipo::Escala) && m.min.is_empty() && m.max.is_empty() {
                (m.min, m.max) = ("0".into(), "10".into());
            }
            datos.set_molde(m);
            mostrar_alertas(t, datos);
            Ok(())
        });
    }
}

impl Sesion {
    pub fn cerrar_plantilla(&mut self, datos: &Datos<'_>) {
        (self.molde, self.vista) = (None, None);
        self.cerrar_nota(datos);
        datos.set_vista_plantillas(VistaPlantillas::Lista);
        datos.set_plantilla_tocada(false);
        datos.set_plantilla_nombre("".into());
        datos.set_plantilla_descripcion("".into());
        datos.set_plantilla_campos(ModelRc::default());
        datos.set_molde(CampoPlantilla::default());
        datos.set_alertas(ModelRc::default());
        datos.set_plantillas(ModelRc::default());
    }
}

fn empezar_molde(t: &Textos<'_>, datos: &Datos<'_>, s: &Sesion) {
    datos.set_aviso("".into());
    datos.set_plantilla_tocada(false);
    s.mostrar_molde(t, datos);
    datos.set_vista_plantillas(VistaPlantillas::Editar);
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_abrir_plantilla, |app, uid| app.abrir_plantilla(&uid));
    al!(on_nueva_plantilla, |app| app.nueva_plantilla());
    al!(on_editar_plantilla, |app, copia| app.editar_plantilla(copia));
    al!(on_guardar_plantilla, |app| app.guardar_plantilla());
    al!(on_tocar_plantilla, |app| app.tocar());
    al!(on_elegir_molde, |app, i| app.mover_molde(|m| m.lugar = (i.max(0) as usize).min(m.campos.len() - 1)));
    al!(on_agregar_molde, |app| {
        app.mover_molde(|m| {
            let c = nuevo_campo(libre('c', m.campos.iter().map(|(_, c)| c.id.as_str())));
            m.campos.push((para_editar(&c, ""), c));
            m.lugar = m.campos.len() - 1;
        });
        app.tocar();
    });
    al!(on_quitar_molde, |app| {
        app.mover_molde(|m| {
            if m.campos.len() > 1 {
                m.campos.remove(m.lugar);
                m.lugar = m.lugar.min(m.campos.len() - 1);
            }
        });
        app.tocar();
    });
    al!(on_mover_molde, |app, cambio| {
        app.mover_molde(|m| {
            let a = m.lugar.saturating_add_signed(cambio as isize);
            if a < m.campos.len() {
                m.campos.swap(m.lugar, a);
                m.lugar = a;
            }
        });
        app.tocar();
    });
    al!(on_tipo_molde, |app| {
        app.cambiar_tipo();
        app.tocar();
    });
    al!(on_opciones_molde, |app| {
        app.con_textos(|t, datos, _| {
            mostrar_alertas(t, datos);
            Ok(())
        });
        app.tocar();
    });
    al!(on_plantilla_por_defecto, |app| {
        let mut uid = None;
        let bien = app.con(|_, s| {
            uid = s.vista.as_ref().map(|v| v.uid.clone());
            uid.as_ref().map_or(Ok(()), |uid| s.boveda.usar_por_defecto(uid))
        });
        if let (true, Some(uid)) = (bien, uid) {
            app.abrir_plantilla(&uid);
            app.avisar("plantilla_defecto");
        }
    });
    al!(on_archivar_plantilla, |app, archivar| {
        let mut uid = None;
        let bien = app.con(|_, s| {
            uid = s.vista.as_ref().map(|v| v.uid.clone());
            uid.as_ref().map_or(Ok(()), |uid| s.boveda.archivar_plantilla(uid, archivar))
        });
        if let (true, Some(uid)) = (bien, uid) {
            app.abrir_plantilla(&uid);
            app.avisar(if archivar { "plantilla_archivada" } else { "plantilla_activa" });
        }
    });
}
