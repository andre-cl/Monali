//! Las notas del expediente abierto: la lista, lo que se escribe campo por campo, la firma y los anexos.

use std::collections::BTreeMap;
use std::rc::Rc;

use jiff::civil::Date;
use jiff::tz::TimeZone;
use monali_nucleo::bitacora::Accion;
use monali_nucleo::editor::{Doc, Editor};
use monali_nucleo::notas::{Borrador, Firma, Nota};
use monali_nucleo::pacientes::Paciente;
use monali_nucleo::perfil::Perfil as MiPerfil;
use monali_nucleo::plantilla::{Campo, Plantilla, Tipo, en_idioma};
use monali_nucleo::plantillas::Version;
use monali_nucleo::{Error, Resultado, agenda, markdown, pdf};
use serde_json::{Map, Number, Value, json};
use slint::{ComponentHandle, ModelRc, SharedString};

use crate::cuenta::hora;
use crate::{Acciones, App, Clase, Confirmar, Datos, Fila, Pregunta, Sesion, Textos, VistaNotas, modelo};

/// Cuántas letras de un texto se muestran en una lista.
const INICIO: usize = 60;

/// La nota que se está escribiendo.
pub struct Abierta {
    /// `None`: todavía no se guarda ni una vez.
    pub uid: Option<String>,
    version: Version,
    campos: Map<String, Value>,
    /// Lo tecleado que no es una fecha o un número de ese campo. No se puede guardar.
    malos: BTreeMap<String, String>,
    /// El campo que está a la vista.
    lugar: usize,
    /// Cuántos lleva.
    pub adjuntos: i32,
}

impl Abierta {
    fn campo(&self) -> Option<&Campo> {
        self.version.plantilla.campos.get(self.lugar)
    }

    fn poner(&mut self, valor: Value) {
        let Some(id) = self.campo().map(|c| c.id.clone()) else { return };
        self.malos.remove(&id);
        if monali_nucleo::plantilla::vacio(&valor) {
            self.campos.remove(&id);
        } else {
            self.campos.insert(id, valor);
        }
    }

    pub fn a_medias(&self) -> bool {
        !self.malos.is_empty()
    }

    pub fn borrador<'a>(&'a self, expediente: &'a str) -> Borrador<'a> {
        Borrador {
            uid: self.uid.as_deref(),
            expediente,
            plantilla: &self.version.uid,
            version: self.version.numero,
            campos: &self.campos,
        }
    }
}

fn clase(tipo: Tipo) -> Clase {
    match tipo {
        Tipo::TextoEnriquecido => Clase::Formato,
        Tipo::SiNo | Tipo::Seleccion => Clase::Opciones,
        Tipo::TextoCorto | Tipo::Escala | Tipo::Fecha | Tipo::Numero => Clase::Renglon,
    }
}

fn fecha_local(iso: &str) -> String {
    iso.parse::<Date>().map_or_else(|_| iso.to_owned(), |f| f.strftime("%d/%m/%Y").to_string())
}

/// Lo tecleado en un campo de un renglón. `None`: no es una fecha o un número.
fn leer_valor(tipo: Tipo, texto: &str) -> Option<Value> {
    let limpio = texto.trim();
    if limpio.is_empty() {
        return Some(Value::Null);
    }
    match tipo {
        Tipo::Fecha => Some(Date::strptime("%d/%m/%Y", limpio).ok()?.to_string().into()),
        Tipo::Escala | Tipo::Numero => match limpio.parse::<i64>() {
            Ok(n) => Some(n.into()),
            Err(_) => Number::from_f64(limpio.parse().ok()?).map(Value::Number),
        },
        _ => Some(texto.into()),
    }
}

/// El valor como se vuelve a escribir en su campo.
fn escrito(tipo: Tipo, v: &Value) -> String {
    match v {
        Value::String(s) if tipo == Tipo::Fecha => fecha_local(s),
        Value::String(s) => s.clone(),
        otro => otro.to_string(),
    }
}

/// El valor como se lee.
fn leido(t: &Textos<'_>, c: &Campo, v: &Value) -> String {
    match c.tipo {
        Tipo::SiNo => if v == true { t.get_si() } else { t.get_no() }.into(),
        Tipo::Escala => format!("{v} / {}", c.max.unwrap_or_default()),
        Tipo::Seleccion => {
            let opcion = c.opciones.iter().flatten().find(|o| *v == *o.valor);
            opcion.map_or("", |o| en_idioma(&o.etiqueta, &t.get_idioma())).to_owned()
        }
        tipo => escrito(tipo, v),
    }
}

/// Las primeras letras de un texto con formato, sin sus marcas.
fn inicio(md: &str) -> String {
    let doc = Doc::de_markdown(md);
    let texto = doc.as_ref().map_or(md, Doc::texto);
    let mut out: String = texto.split_whitespace().collect::<Vec<_>>().join(" ");
    if let Some((corte, _)) = out.char_indices().nth(INICIO) {
        out.truncate(corte);
        out.push('…');
    }
    out
}

fn resumen(t: &Textos<'_>, c: &Campo, v: &Value) -> String {
    match v.as_str() {
        Some(md) if c.tipo == Tipo::TextoEnriquecido => inicio(md),
        _ => leido(t, c, v),
    }
}

/// Los campos que tienen algo, con su valor.
fn llenos<'a>(
    p: &'a Plantilla,
    campos: &'a Map<String, Value>,
) -> impl Iterator<Item = (&'a Campo, &'a Value)> {
    p.campos.iter().filter_map(|c| Some((c, campos.get(&c.id)?)))
}

fn nombre_de(t: &Textos<'_>, p: &Plantilla) -> String {
    en_idioma(&p.nombre, &t.get_idioma()).to_owned()
}

/// En el orden de `Textos.firma`; 0 es un borrador.
fn estado(n: &Nota) -> i32 {
    match n.firmada {
        None => 0,
        Some((_, Firma::Verifica)) => 1,
        Some((_, Firma::NoVerifica)) => 2,
        Some((_, Firma::SinComprobar)) => 3,
    }
}

/// La nota completa, en Markdown, para leerla en una sola página.
fn para_leer(t: &Textos<'_>, p: &Plantilla, n: &Nota, zona: &TimeZone) -> String {
    let literal = |texto: &str| Doc::de_texto(texto).a_markdown();
    let mut out = vec![];
    let contenido = n.contenido.clone().unwrap_or_default();
    for (c, v) in llenos(p, &contenido.campos) {
        out.push(format!("## {}", literal(en_idioma(&c.etiqueta, &t.get_idioma()))));
        let texto = match v.as_str() {
            Some(md) if c.tipo == Tipo::TextoEnriquecido => md.to_owned(),
            _ => literal(&leido(t, c, v)),
        };
        let alerta = contenido.alertas.contains(&c.id);
        out.push(if alerta { format!("{texto} (**{}**)", t.get_alerta()) } else { texto });
    }
    for a in &n.anexos {
        out.push(format!("## {}", t.invoke_anexo_del(hora(a.fecha, zona).into())));
        out.push(a.texto.clone().unwrap_or_else(|| t.get_no_abre().into()));
    }
    out.join("\n\n")
}

/// Los datos que esperan las plantillas de Monali (`frontend/src/pdf/datos.ts`).
pub fn datos_pdf<'a>(
    t: &Textos<'_>,
    yo: &MiPerfil,
    pacientes: impl Iterator<Item = &'a Paciente>,
    p: &Plantilla,
    n: &Nota,
) -> Value {
    let s = |v: SharedString| v.to_string();
    let zona = yo.zona();
    let hoy = agenda::hoy(&zona).strftime("%d/%m/%Y").to_string();
    let telefono = s(t.get_pdf_telefono());
    let pacientes = pacientes
        .map(|p| json!({ "nombre": p.nombre(), "filas": [[telefono, p.telefono]] }))
        .collect::<Vec<_>>();
    let contenido = n.contenido.clone().unwrap_or_default();
    let campos = llenos(p, &contenido.campos).map(|(c, v)| {
        let etiqueta = en_idioma(&c.etiqueta, &t.get_idioma());
        match v.as_str() {
            Some(md) if c.tipo == Tipo::TextoEnriquecido => {
                json!({ "etiqueta": etiqueta, "arbol": markdown::arbol(md) })
            }
            _ => {
                let texto = leido(t, c, v);
                let alerta = contenido.alertas.contains(&c.id);
                let texto = if alerta { format!("{texto} ({})", t.get_alerta()) } else { texto };
                json!({ "etiqueta": etiqueta, "texto": texto })
            }
        }
    });
    let anexos = n.anexos.iter().map(|a| {
        let texto = a.texto.clone().unwrap_or_else(|| t.get_no_abre().into());
        json!({
            "titulo": s(t.invoke_anexo_del(hora(a.fecha, &zona).into())),
            "arbol": markdown::arbol(&texto),
        })
    });
    let fecha = n.firmada.map_or(n.actualizada, |(fecha, _)| fecha);
    json!({
        "tipo": "nota",
        "idioma": s(t.get_idioma()),
        "titulo": s(t.get_pdf_titulo()),
        "generado": hoy,
        "organizacion": yo.consultorio,
        "profesionista": { "nombre": yo.nombre, "cedula": yo.cedula },
        "textos": {
            "leyenda": s(t.get_pdf_leyenda()), "pagina": s(t.get_pdf_pagina()), "de": s(t.get_pdf_de()),
            "hash": s(t.get_pdf_hash()), "cedula": s(t.get_pdf_cedula()), "anexos": s(t.get_pdf_anexos()),
        },
        "pacientes": pacientes,
        "secciones": [],
        "notas": [{
            "titulo": nombre_de(t, p),
            "meta": [hora(fecha, &zona), s(t.invoke_firma(estado(n)))],
            "sha256": n.sha256,
            "campos": campos.collect::<Vec<_>>(),
            "anexos": anexos.collect::<Vec<_>>(),
        }],
        "indice": [],
    })
}

impl Sesion {
    /// Pasa a la nota lo que está escrito en el editor.
    fn recoger(&mut self, datos: &Datos<'_>) {
        if !std::mem::take(&mut self.tocado) {
            return;
        }
        let texto = match &self.editor {
            Some(e) => e.doc().a_markdown(),
            None => datos.get_nota().into(),
        };
        if let Some(n) = &mut self.nota {
            n.poner(texto.into());
        }
    }

    /// Guarda el borrador de la nota, si cambió.
    pub fn guardar_borrador_de_nota(&mut self, t: &Textos<'_>, datos: &Datos<'_>) -> Resultado<()> {
        self.recoger(datos);
        let (Some(n), Some(e)) = (&mut self.nota, &self.expediente) else { return Ok(()) };
        // Abrir una nota nueva y no escribir nada no la crea.
        if n.uid.is_some() || !n.campos.is_empty() {
            n.uid = Some(self.boveda.guardar_nota(&n.borrador(&e.uid))?);
            let ahora = jiff::Timestamp::now().as_millisecond();
            let ahora = hora(ahora, &self.boveda.perfil()?.zona());
            datos.set_guardado_a(ahora.split(' ').next_back().unwrap_or_default().into());
        }
        self.mostrar_campos(t, datos);
        Ok(())
    }

    /// La lista de campos, con lo que lleva cada uno.
    fn mostrar_campos(&self, t: &Textos<'_>, datos: &Datos<'_>) {
        let Some(n) = &self.nota else { return };
        let p = &n.version.plantilla;
        let alertas = p.revisar(&n.campos, false).unwrap_or_default();
        let filas = p.campos.iter().enumerate().map(|(i, c)| {
            let obligatorio = if c.obligatorio == Some(true) { " *" } else { "" };
            let detalle = match n.malos.get(&c.id) {
                Some(malo) => malo.clone(),
                None => n.campos.get(&c.id).map(|v| resumen(t, c, v)).unwrap_or_default(),
            };
            Fila {
                uid: i.to_string().into(),
                nombre: format!("{}{obligatorio}", en_idioma(&c.etiqueta, &t.get_idioma())).into(),
                detalle: detalle.into(),
                numero: 0,
                alerta: alertas.contains(&c.id.as_str()),
            }
        });
        datos.set_campos(modelo(filas.collect()));
        let actual = n.campo().is_some_and(|c| alertas.contains(&c.id.as_str()));
        datos.set_con_alerta(actual);
    }

    /// El campo elegido, listo para contestarse.
    fn mostrar_campo(&mut self, t: &Textos<'_>, datos: &Datos<'_>) {
        let Some(n) = &self.nota else { return };
        let Some(c) = n.campo() else { return };
        let idioma = t.get_idioma();
        let valor = n.campos.get(&c.id);
        let texto = valor.map(|v| escrito(c.tipo, v)).unwrap_or_default();
        let pista = match c.tipo {
            Tipo::Escala => format!("{}–{}", c.min.unwrap_or_default(), c.max.unwrap_or_default()),
            Tipo::Fecha => t.get_pista_fecha().into(),
            _ => String::new(),
        };
        datos.set_pregunta(Pregunta {
            clase: clase(c.tipo),
            etiqueta: en_idioma(&c.etiqueta, &idioma).into(),
            ayuda: en_idioma(c.ayuda(), &idioma).into(),
            pista: pista.into(),
            obligatoria: c.obligatorio == Some(true),
        });
        let malo = n.malos.get(&c.id);
        datos.set_malo(malo.is_some());
        let (mut opciones, mut opcion) = (vec![t.get_sin_contestar()], 0);
        match clase(c.tipo) {
            Clase::Formato => {
                self.editor = Editor::de_markdown(&texto);
                datos.set_con_formato(self.editor.is_some());
                datos.set_nota(texto.into());
            }
            Clase::Renglon => datos.set_respuesta(malo.unwrap_or(&texto).into()),
            Clase::Opciones if c.tipo == Tipo::SiNo => {
                opciones.extend([t.get_si(), t.get_no()]);
                opcion = valor.map_or(0, |v| if v == true { 1 } else { 2 });
            }
            Clase::Opciones => {
                let todas = c.opciones.iter().flatten();
                let elegida = valor.and_then(Value::as_str);
                let lugar = todas.clone().position(|o| Some(o.valor.as_str()) == elegida);
                opcion = lugar.map_or(0, |i| i + 1);
                opciones.extend(todas.map(|o| SharedString::from(en_idioma(&o.etiqueta, &idioma))));
            }
        }
        datos.set_opciones(modelo(opciones));
        datos.set_opcion(opcion as i32);
        datos.set_campo(n.lugar as i32);
        self.mostrar_campos(t, datos);
    }

    /// Vuelve a leer las notas. Queda en la bitácora.
    fn leer_notas(&mut self, t: &Textos<'_>, datos: &Datos<'_>) -> Resultado<()> {
        self.cerrar_nota(datos);
        let Some(e) = &self.expediente else { return Ok(()) };
        self.notas = self.boveda.notas(&e.uid)?;
        self.notas.reverse(); // la más nueva primero
        let zona = self.boveda.perfil()?.zona();
        let (mut filas, mut alerta) = (vec![], None);
        for n in &self.notas {
            let p = self.boveda.plantilla(&n.plantilla, n.version)?.plantilla;
            let campos = n.contenido.as_ref().map(|c| &c.campos);
            let texto = campos.and_then(|v| {
                let mut textos = llenos(&p, v).filter(|(c, _)| c.tipo == Tipo::TextoEnriquecido);
                textos.next().and_then(|(_, v)| v.as_str()).map(inicio)
            });
            let nombre = [Some(hora(n.creada, &zona)), Some(nombre_de(t, &p)), texto];
            filas.push(Fila {
                uid: (&n.uid).into(),
                nombre: nombre.into_iter().flatten().collect::<Vec<_>>().join(" · ").into(),
                detalle: "".into(),
                numero: estado(n) + 4 * n.anexos.len() as i32,
                alerta: n.con_alerta,
            });
            // Los campos con alerta de la última que se firmó.
            if let Some((fecha, _)) = n.firmada
                && alerta.as_ref().is_none_or(|(otra, _)| fecha > *otra)
            {
                let ids = n.contenido.as_ref().map(|c| c.alertas.as_slice()).unwrap_or_default();
                let nombres = p.campos.iter().filter(|c| ids.contains(&c.id));
                let nombres = nombres.map(|c| en_idioma(&c.etiqueta, &t.get_idioma())).collect::<Vec<_>>();
                let nombres = if nombres.is_empty() && n.con_alerta {
                    t.get_no_abre().into()
                } else {
                    nombres.join(", ")
                };
                alerta = Some((fecha, nombres));
            }
        }
        datos.set_notas(modelo(filas));
        datos.set_alerta_de(alerta.map(|(_, nombres)| nombres).unwrap_or_default().into());
        Ok(())
    }

    pub fn cerrar_nota(&mut self, datos: &Datos<'_>) {
        (self.nota, self.editor, self.leida) = (None, None, None);
        (self.pendiente, self.tocado) = (false, false);
        datos.set_vista_notas(VistaNotas::Lista);
        datos.set_confirmar(Confirmar::Nada);
        datos.set_solo_lectura(false);
        datos.set_anexando(false);
        datos.set_guardado(true);
        Self::cerrar_adjuntos(datos);
        for texto in [
            Datos::set_nota,
            Datos::set_escrito,
            Datos::set_anexo,
            Datos::set_respuesta,
            Datos::set_guardado_a,
            Datos::set_nota_titulo,
        ] {
            texto(datos, "".into());
        }
        datos.set_pregunta(Pregunta::default());
        datos.set_campos(ModelRc::default());
        datos.set_opciones(ModelRc::default());
        datos.set_tramos(ModelRc::default());
        datos.set_seleccion(ModelRc::default());
    }
}

impl App {
    /// Como `con`, y con los textos de la ventana.
    pub fn con_textos(&self, f: impl FnOnce(&Textos<'_>, &Datos<'_>, &mut Sesion) -> Resultado<()>) -> bool {
        let Some(v) = self.ventana.upgrade() else { return false };
        self.con(|datos, s| f(&v.global::<Textos>(), datos, s))
    }

    pub fn ver_notas(&self) {
        self.con_textos(|t, datos, s| s.leer_notas(t, datos));
    }

    pub fn guardar_nota(&self) -> bool {
        self.con_textos(|t, datos, s| {
            if s.pendiente && s.nota.is_some() {
                s.guardar_borrador_de_nota(t, datos)?;
                s.pendiente = false;
                datos.set_guardado(true);
            }
            Ok(())
        })
    }

    fn escribir_en(&self, abierta: Abierta) {
        self.con_textos(|t, datos, s| {
            s.cerrar_nota(datos);
            datos.set_nota_titulo(nombre_de(t, &abierta.version.plantilla).into());
            datos.set_adjuntos_nota(abierta.adjuntos);
            s.nota = Some(abierta);
            s.mostrar_campo(t, datos);
            datos.set_aviso("".into());
            datos.set_vista_notas(VistaNotas::Escribir);
            Ok(())
        });
        self.editar(|_, _| false);
    }

    fn nueva_nota(&self) {
        let mut version = None;
        self.con(|_, s| {
            version = Some(s.boveda.plantilla_por_defecto()?);
            Ok(())
        });
        if let Some(version) = version {
            let (campos, malos) = Default::default();
            self.escribir_en(Abierta { uid: None, version, campos, malos, lugar: 0, adjuntos: 0 });
        }
    }

    /// Un borrador se sigue escribiendo. Una firmada, o la que no abre, solo se lee.
    fn abrir_nota(&self, uid: &str) {
        let mut borrador = None;
        self.con_textos(|t, datos, s| {
            let nota = s.notas.iter().find(|n| n.uid == uid).cloned().ok_or(Error::NoEsta)?;
            let version = s.boveda.plantilla(&nota.plantilla, nota.version)?;
            if let (None, Some(c)) = (nota.firmada, &nota.contenido) {
                let campos = c.campos.clone();
                borrador = Some(Abierta {
                    uid: Some(uid.into()),
                    version,
                    campos,
                    malos: BTreeMap::new(),
                    lugar: 0,
                    adjuntos: nota.adjuntos.len() as i32,
                });
                return Ok(());
            }
            s.cerrar_nota(datos);
            let zona = s.boveda.perfil()?.zona();
            let texto = para_leer(t, &version.plantilla, &nota, &zona);
            s.editor = Editor::de_markdown(&texto);
            datos.set_con_formato(s.editor.is_some());
            datos.set_nota(texto.into());
            datos.set_nota_titulo(nombre_de(t, &version.plantilla).into());
            datos.set_nota_estado(estado(&nota));
            datos.set_nota_fecha(hora(nota.firmada.map_or(nota.actualizada, |(f, _)| f), &zona).into());
            datos.set_nota_abre(nota.contenido.is_some());
            datos.set_solo_lectura(true);
            // Un anexo que se quedó a medias.
            let a_medias = if nota.firmada.is_some() { s.boveda.borrador_anexo(uid)? } else { None };
            let anexando = a_medias.is_some() || !nota.por_anexar.is_empty();
            let de_anexos: usize = nota.anexos.iter().map(|a| a.adjuntos.len()).sum();
            datos.set_adjuntos_nota((nota.adjuntos.len() + de_anexos) as i32);
            datos.set_adjuntos_anexo(nota.por_anexar.len() as i32);
            datos.set_anexando(anexando);
            datos.set_aviso(if anexando { "recuperado" } else { "" }.into());
            datos.set_anexo(a_medias.unwrap_or_default().into());
            datos.set_vista_notas(VistaNotas::Leer);
            s.leida = Some((nota, version.plantilla));
            Ok(())
        });
        match borrador {
            Some(abierta) => self.escribir_en(abierta),
            None => self.editar(|_, _| false),
        }
    }

    fn elegir_campo(&self, lugar: usize) {
        self.con_textos(|t, datos, s| {
            s.recoger(datos);
            if let Some(n) = &mut s.nota {
                n.lugar = lugar.min(n.version.plantilla.campos.len().saturating_sub(1));
                s.mostrar_campo(t, datos);
            }
            Ok(())
        });
        self.editar(|_, _| false);
    }

    fn contestar(&self, f: impl FnOnce(&mut Abierta) -> bool) {
        self.con_textos(|t, datos, s| {
            let Some(n) = &mut s.nota else { return Ok(()) };
            datos.set_malo(!f(n));
            s.pendiente = true;
            datos.set_guardado(false);
            s.mostrar_campos(t, datos);
            Ok(())
        });
    }

    /// Lo tecleado en un campo de un renglón.
    fn responder(&self, texto: &str) {
        self.contestar(|n| {
            let Some(c) = n.campo().cloned() else { return true };
            let valor = leer_valor(c.tipo, texto).filter(|v| {
                let uno = Map::from_iter([(c.id.clone(), v.clone())]);
                n.version.plantilla.revisar(&uno, false).is_ok()
            });
            let bien = valor.is_some();
            n.poner(valor.unwrap_or_default());
            if !bien {
                n.malos.insert(c.id, texto.into());
            }
            bien
        });
    }

    fn elegir_opcion(&self, lugar: usize) {
        self.contestar(|n| {
            let Some(c) = n.campo() else { return true };
            let valor = match lugar {
                0 => Value::Null,
                i if c.tipo == Tipo::SiNo => (i == 1).into(),
                i => c.opciones.iter().flatten().nth(i - 1).map_or(Value::Null, |o| o.valor.clone().into()),
            };
            n.poner(valor);
            true
        });
    }

    /// Lleva a un campo que no deja seguir.
    fn corregir(&self, id: &str, codigo: &str) {
        let mut lugar = None;
        self.con(|_, s| {
            let campos = s.nota.iter().flat_map(|n| &n.version.plantilla.campos);
            lugar = campos.enumerate().find(|(_, c)| c.id == id).map(|(i, _)| i);
            Ok(())
        });
        if let Some(lugar) = lugar {
            self.elegir_campo(lugar);
            self.con(|datos, _| {
                datos.set_aviso("".into());
                datos.set_confirmar(Confirmar::Nada);
                Ok(())
            });
            self.fallar(codigo);
        }
    }

    /// `false`, y lleva al campo, si hay un valor que no se puede guardar.
    pub fn sin_valores_malos(&self) -> bool {
        let malo = {
            let sesion = self.sesion.borrow();
            let nota = sesion.as_ref().and_then(|s| s.nota.as_ref());
            nota.and_then(|n| n.malos.keys().next().cloned())
        };
        if let Some(id) = &malo {
            self.corregir(id, "campo_malo");
        }
        malo.is_none()
    }

    /// Primero revisa que no falte nada; luego hay que confirmar.
    fn pedir_firma(&self) {
        if !self.sin_valores_malos() || !self.guardar_nota() {
            return;
        }
        let mut falta = None;
        self.con(|datos, s| {
            let Some(n) = &s.nota else { return Ok(()) };
            match n.version.plantilla.revisar(&n.campos, true) {
                Ok(_) => datos.set_confirmar(Confirmar::Firmar),
                Err(id) => falta = Some(id.to_owned()),
            }
            datos.set_aviso("".into());
            Ok(())
        });
        if let Some(id) = falta {
            self.corregir(&id, "nota_campo");
        }
    }

    fn firmar(&self) {
        let mut firmada = None;
        let bien = self.con_textos(|t, datos, s| {
            s.recoger(datos);
            let (Some(n), Some(e)) = (&s.nota, &s.expediente) else { return Ok(()) };
            firmada = Some(s.boveda.firmar_nota(&n.borrador(&e.uid))?);
            s.leer_notas(t, datos)
        });
        if let (true, Some(uid)) = (bien, firmada) {
            self.abrir_nota(&uid);
            self.avisar("firmada");
        }
    }

    fn descartar_nota(&self) {
        let bien = self.con_textos(|t, datos, s| {
            let abierta = s.nota.as_ref().and_then(|n| n.uid.clone());
            // Un borrador que no abre también se puede descartar.
            let sin_abrir = s.leida.as_ref().filter(|(n, _)| n.firmada.is_none()).map(|(n, _)| n.uid.clone());
            if let Some(uid) = abierta.or(sin_abrir) {
                s.boveda.descartar_nota(&uid)?;
            }
            s.leer_notas(t, datos)
        });
        if bien {
            self.avisar("descartada");
        }
    }

    /// Con algo escrito, primero hay que confirmar: otra plantilla tiene otros campos.
    fn pedir_plantilla(&self, seguro: bool) {
        self.con_textos(|t, datos, s| {
            s.recoger(datos);
            let Some(n) = &s.nota else { return Ok(()) };
            if !seguro && (!n.campos.is_empty() || n.a_medias()) {
                datos.set_confirmar(Confirmar::Cambiar);
                return Ok(());
            }
            s.mostrar_plantillas(t, datos, false)?;
            datos.set_confirmar(Confirmar::Nada);
            datos.set_vista_notas(VistaNotas::Elegir);
            Ok(())
        });
    }

    fn cambiar_plantilla(&self, uid: &str) {
        let mut nueva = None;
        self.con(|_, s| {
            let version = s.boveda.plantillas()?.into_iter().find(|v| v.uid == uid).ok_or(Error::NoEsta)?;
            let Some(n) = &s.nota else { return Ok(()) };
            let (campos, malos) = Default::default();
            let nota = Abierta { uid: n.uid.clone(), version, campos, malos, lugar: 0, adjuntos: n.adjuntos };
            if let (Some(_), Some(e)) = (&nota.uid, &s.expediente) {
                s.boveda.guardar_nota(&nota.borrador(&e.uid))?;
            }
            nueva = Some(nota);
            Ok(())
        });
        if let Some(nota) = nueva {
            self.escribir_en(nota);
        }
    }

    /// Aparta el anexo que se está escribiendo, si cambió.
    pub fn apartar_anexo(&self) -> bool {
        self.con(|datos, s| {
            if let (true, Some((n, _))) = (s.pendiente, &s.leida) {
                s.boveda.guardar_borrador_anexo(&n.uid, &datos.get_anexo())?;
                s.pendiente = false;
                datos.set_guardado(true);
            }
            Ok(())
        })
    }

    fn agregar_anexo(&self) {
        let mut uid = None;
        let bien = self.con_textos(|t, datos, s| {
            let Some((n, _)) = &s.leida else { return Ok(()) };
            datos.set_aviso("".into());
            s.boveda.anexar(&n.uid, &datos.get_anexo())?;
            uid = Some(n.uid.clone());
            s.leer_notas(t, datos)
        });
        if let (true, Some(uid)) = (bien, uid) {
            self.abrir_nota(&uid);
            self.avisar("anexo");
        }
    }

    fn cancelar_anexo(&self) {
        self.con(|datos, s| {
            if let Some((n, _)) = &s.leida {
                s.boveda.descartar_anexo(&n.uid)?;
            }
            s.pendiente = false;
            datos.set_guardado(true);
            datos.set_anexo("".into());
            datos.set_adjuntos_anexo(0);
            datos.set_confirmar(Confirmar::Nada);
            datos.set_anexando(false);
            datos.set_aviso("".into());
            Ok(())
        });
    }

    /// La nota abierta, tal como está guardada, en un PDF.
    pub fn pdf_de_la_nota(&self) -> Option<Vec<u8>> {
        let v = self.ventana.upgrade()?;
        let mut bytes = None;
        self.con(|_, s| {
            let Some(e) = &s.expediente else { return Ok(()) };
            let abierta = s.nota.as_ref().and_then(|n| Some((n.uid.as_deref()?, &n.version.plantilla)));
            let (nota, plantilla) = match (abierta, &s.leida) {
                (Some((uid, p)), _) => {
                    let nota = s.boveda.notas(&e.uid)?.into_iter().find(|n| n.uid == uid);
                    (nota.ok_or(Error::NoEsta)?, p)
                }
                (None, Some((n, p))) => (n.clone(), p),
                (None, None) => return Err(Error::Dato("nota_vacia")),
            };
            let pacientes = s.pacientes.iter().filter(|p| e.pacientes.contains(&p.uid));
            let datos = datos_pdf(&v.global::<Textos>(), &s.boveda.perfil()?, pacientes, plantilla, &nota);
            bytes = Some(pdf::crear(pdf::Plantilla::Nota, &datos)?);
            Ok(())
        });
        bytes
    }

    /// Pregunta dónde guardar un PDF. Se llama sin la sesión tomada: el diálogo deja correr los demás eventos de la
    /// ventana.
    pub fn elegir_pdf(&self, nombre: &str) -> Option<std::path::PathBuf> {
        let v = self.ventana.upgrade()?;
        let dialogo = rfd::FileDialog::new()
            .set_parent(&v.window().window_handle())
            .set_file_name(nombre)
            .add_filter("PDF", &["pdf"]);
        let ruta = dialogo.save_file();
        self.actividad();
        ruta
    }

    fn crear_pdf(&self) {
        if !self.guardar() {
            return;
        }
        let (Some(bytes), Some(v)) = (self.pdf_de_la_nota(), self.ventana.upgrade()) else { return };
        if let Some(ruta) = self.elegir_pdf(&v.global::<Textos>().get_pdf_archivo()) {
            self.con(|_, s| {
                std::fs::write(ruta, bytes)?;
                let expediente = s.expediente.as_ref().map_or("", |e| &e.uid);
                s.boveda.registrar(Accion::ExpedientePdf, expediente, &[])
            });
        }
    }
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_nueva_nota, |app| app.nueva_nota());
    al!(on_abrir_nota, |app, uid| app.abrir_nota(&uid));
    al!(on_elegir_campo, |app, lugar| app.elegir_campo(lugar.max(0) as usize));
    al!(on_responder, |app, texto| app.responder(&texto));
    al!(on_elegir_opcion, |app, lugar| app.elegir_opcion(lugar.max(0) as usize));
    al!(on_pedir_firma, |app| app.pedir_firma());
    al!(on_firmar, |app| app.firmar());
    al!(on_descartar_nota, |app| app.descartar_nota());
    al!(on_pedir_plantilla, |app, seguro| app.pedir_plantilla(seguro));
    al!(on_cambiar_plantilla, |app, uid| app.cambiar_plantilla(&uid));
    al!(on_agregar_anexo, |app| app.agregar_anexo());
    al!(on_cancelar_anexo, |app| app.cancelar_anexo());
    al!(on_pdf, |app| app.crear_pdf());
}
