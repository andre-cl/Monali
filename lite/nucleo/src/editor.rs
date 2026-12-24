//! El documento que se edita en una nota: texto con negritas, cursivas, títulos y listas.
//!
//! Se guarda como Markdown, igual que en Monali. El texto plano vive en un solo `String` (un párrafo por
//! renglón) para que el campo de Slint, que solo conoce texto simple, comparta las mismas posiciones.

use pulldown_cmark::{Event, Tag, TagEnd};

use crate::markdown::{eventos, nivel_de};

pub const NEGRITA: u8 = 1;
pub const CURSIVA: u8 = 2;
/// Salto de renglón dentro del mismo párrafo (Mayús+Intro).
pub const SALTO: char = '\u{2028}';
const FOTOS: usize = 200;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Tipo {
    Normal,
    Titulo(u8),
    Vineta,
    Numero,
}

impl Tipo {
    fn es_lista(self) -> bool {
        matches!(self, Self::Vineta | Self::Numero)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Doc {
    texto: String,
    /// Una por byte de `texto`.
    marcas: Vec<u8>,
    /// Uno por renglón de `texto`.
    tipos: Vec<Tipo>,
}

pub struct Parrafo<'a> {
    pub inicio: usize,
    pub texto: &'a str,
    pub marcas: &'a [u8],
    pub tipo: Tipo,
    /// Su lugar en la lista numerada; 0 si no está en una.
    pub numero: usize,
}

impl Doc {
    fn vacio() -> Self {
        Self { texto: String::new(), marcas: vec![], tipos: vec![] }
    }

    fn agrega(&mut self, texto: &str, marca: u8) {
        self.texto.push_str(texto);
        self.marcas.resize(self.texto.len(), marca);
    }

    fn abre_parrafo(&mut self, tipo: Tipo) {
        if !self.tipos.is_empty() {
            self.agrega("\n", 0);
        }
        self.tipos.push(tipo);
    }

    /// `None` si trae algo que el editor no sabe mostrar (tablas, citas, ligas, listas anidadas…):
    /// abrirlo aquí lo perdería al guardar.
    pub fn de_markdown(md: &str) -> Option<Self> {
        let mut doc = Self::vacio();
        let (mut marca, mut lista) = (0, None);
        let mut en_item = 0; // párrafos vistos en el punto actual
        for evento in eventos(md) {
            match evento {
                Event::Start(Tag::Paragraph) if lista.is_some() => {
                    en_item += 1;
                    if en_item > 1 {
                        return None;
                    }
                }
                Event::Start(Tag::Paragraph) => doc.abre_parrafo(Tipo::Normal),
                Event::Start(Tag::Heading { level, .. }) if lista.is_none() => {
                    doc.abre_parrafo(Tipo::Titulo(nivel_de(level) as u8));
                }
                Event::Start(Tag::List(inicio)) if lista.is_none() && matches!(inicio, None | Some(1)) => {
                    let tipo = if inicio.is_some() { Tipo::Numero } else { Tipo::Vineta };
                    if doc.tipos.last() == Some(&tipo) {
                        return None; // dos listas seguidas se volverían una
                    }
                    lista = Some(tipo);
                }
                Event::Start(Tag::Item) => {
                    en_item = 0;
                    doc.abre_parrafo(lista?);
                }
                Event::Start(Tag::Strong) => marca |= NEGRITA,
                Event::Start(Tag::Emphasis) => marca |= CURSIVA,
                Event::End(TagEnd::Strong) => marca &= !NEGRITA,
                Event::End(TagEnd::Emphasis) => marca &= !CURSIVA,
                Event::End(TagEnd::List(_)) => lista = None,
                Event::End(_) => {}
                Event::Text(t) | Event::InlineHtml(t) if !t.contains('\n') => doc.agrega(&t, marca),
                Event::SoftBreak => doc.agrega(" ", marca),
                Event::HardBreak => doc.agrega("\u{2028}", marca),
                _ => return None,
            }
        }
        if doc.tipos.is_empty() {
            doc.tipos.push(Tipo::Normal);
        }
        Some(doc)
    }

    /// Texto simple, tal cual: `*` y `#` no son formato.
    pub fn de_texto(texto: &str) -> Self {
        let mut doc = Self::vacio();
        for renglon in texto.split('\n') {
            doc.abre_parrafo(Tipo::Normal);
            doc.agrega(renglon, 0);
        }
        doc
    }

    pub fn a_markdown(&self) -> String {
        let mut out = String::new();
        let mut antes = None;
        let mut numero = 0; // el renglón vacío que se omite no reinicia la cuenta
        for p in self.parrafos() {
            let titulo = matches!(p.tipo, Tipo::Titulo(_));
            let dentro = en_linea(p.texto, p.marcas, titulo);
            if dentro.is_empty() && !p.tipo.es_lista() {
                continue; // Markdown no guarda renglones vacíos
            }
            match antes {
                None => {}
                Some(t) if t == p.tipo && p.tipo.es_lista() => out.push('\n'),
                Some(_) => out.push_str("\n\n"),
            }
            numero = if p.tipo == Tipo::Numero { numero + 1 } else { 0 };
            match p.tipo {
                Tipo::Normal => {}
                Tipo::Titulo(n) => out.extend(std::iter::repeat_n('#', n.into()).chain([' '])),
                Tipo::Vineta => out.push_str("- "),
                Tipo::Numero => out.push_str(&format!("{numero}. ")),
            }
            out.push_str(&dentro);
            antes = Some(p.tipo);
        }
        out
    }

    pub fn texto(&self) -> &str {
        &self.texto
    }

    pub fn parrafos(&self) -> impl Iterator<Item = Parrafo<'_>> {
        let (mut inicio, mut numero) = (0, 0);
        self.texto.split('\n').zip(&self.tipos).map(move |(texto, &tipo)| {
            numero = if tipo == Tipo::Numero { numero + 1 } else { 0 };
            let marcas = &self.marcas[inicio..inicio + texto.len()];
            let p = Parrafo { inicio, texto, marcas, tipo, numero };
            inicio += texto.len() + 1;
            p
        })
    }

    /// En qué renglón cae una posición.
    fn renglon(&self, i: usize) -> usize {
        self.texto[..i].matches('\n').count()
    }

    fn inicio_de_renglon(&self, i: usize) -> usize {
        self.texto[..i].rfind('\n').map_or(0, |n| n + 1)
    }

    fn cambia(&mut self, desde: usize, hasta: usize, puesto: &str, marca: u8) {
        let r = self.renglon(desde);
        let quitados = self.texto[desde..hasta].matches('\n').count();
        let nuevos = puesto.matches('\n').count();
        // Un renglón nuevo sigue la lista, pero no el título.
        let tipo = if self.tipos[r].es_lista() { self.tipos[r] } else { Tipo::Normal };
        self.tipos.splice(r + 1..r + 1 + quitados, std::iter::repeat_n(tipo, nuevos));
        self.texto.replace_range(desde..hasta, puesto);
        self.marcas.splice(desde..hasta, std::iter::repeat_n(marca, puesto.len()));
    }
}

/// Un párrafo en Markdown, con todo lo escrito protegido para que se lea tal cual.
fn en_linea(texto: &str, marcas: &[u8], titulo: bool) -> String {
    #[derive(Clone, Copy)]
    enum Pieza {
        Letra(char),
        Abre(&'static str),
        Cierra(&'static str),
    }
    use Pieza::{Abre, Cierra, Letra};

    // Markdown ignora los espacios al inicio y al final de cada renglón.
    let mut letras: Vec<(char, u8)> = vec![];
    for (i, c) in texto.char_indices() {
        let c = if c == '\t' || (titulo && c == SALTO) { ' ' } else { c };
        let al_inicio = letras.last().is_none_or(|(p, _)| *p == SALTO);
        if al_inicio && (c == ' ' || (letras.is_empty() && c == SALTO)) {
            continue;
        }
        while c == SALTO && letras.last().is_some_and(|(p, _)| *p == ' ') {
            letras.pop();
        }
        letras.push((c, marcas[i]));
    }
    while letras.last().is_some_and(|(c, _)| matches!(*c, ' ' | SALTO)) {
        letras.pop();
    }
    // Un espacio solo lleva formato si lo tienen las letras de los dos lados: `**a **` no es negrita.
    let mut anterior = 0;
    for i in 0..letras.len() {
        if letras[i].0.is_whitespace() {
            let siguiente = letras[i..].iter().find(|(c, _)| !c.is_whitespace()).map_or(0, |l| l.1);
            letras[i].1 = anterior & siguiente;
        } else {
            anterior = letras[i].1;
        }
    }

    const SIGNOS: [(u8, &str); 2] = [(NEGRITA, "**"), (CURSIVA, "_")];
    let dura = |desde: usize, bit: u8| letras[desde..].iter().take_while(|(_, m)| m & bit != 0).count();
    let mut piezas = vec![];
    let mut abiertos: Vec<(u8, &'static str)> = vec![];
    for i in 0..=letras.len() {
        let marca = letras.get(i).map_or(0, |l| l.1);
        // Se cierra desde adentro hasta el último que ya no toca; lo que siga vigente se vuelve a abrir.
        if let Some(n) = abiertos.iter().position(|(bit, _)| marca & bit == 0) {
            piezas.extend(abiertos.drain(n..).rev().map(|(_, s)| Cierra(s)));
        }
        // Nunca se abre en un espacio: `_ a_` no es cursiva.
        let en_espacio = letras.get(i).is_some_and(|(c, _)| c.is_whitespace());
        let mut faltan: Vec<_> =
            SIGNOS.into_iter().filter(|s| !en_espacio && marca & s.0 != 0 && !abiertos.contains(s)).collect();
        faltan.sort_by_key(|(bit, _)| std::cmp::Reverse(dura(i, *bit))); // el más largo, por fuera
        for signo in faltan {
            abiertos.push(signo);
            piezas.push(Abre(signo.1));
        }
        piezas.extend(letras.get(i).map(|l| Letra(l.0)));
    }

    // Un signo pegado a una letra por fuera no siempre cuenta como formato («hola**¡ya!**»). Escribir
    // esa letra como entidad (`&#97;`) lo resuelve sin cambiar lo que se lee.
    let mut entidad = vec![false; piezas.len()];
    let letra = |i: Option<usize>| match i.and_then(|i| piezas.get(i)) {
        Some(Letra(c)) => Some(*c),
        _ => None,
    };
    // Una entidad cuenta a su vez como signo para el formato vecino: se repite hasta que nada cambie.
    let mut cambio = true;
    while std::mem::take(&mut cambio) {
        let mut i = 0;
        while i < piezas.len() {
            let fin = i + piezas[i..].iter().take_while(|p| !matches!(p, Letra(_))).count();
            if fin == i {
                i += 1;
                continue;
            }
            let (antes, despues) = (i.checked_sub(1), Some(fin));
            let (afuera, adentro) = match (piezas[i], piezas[fin - 1]) {
                (Abre(_), Abre(_)) => (antes, despues),
                (Cierra(_), Cierra(_)) => (despues, antes),
                _ => (None, None), // cierra y abre: los signos se protegen entre sí
            };
            let comun = |j: Option<usize>| {
                letra(j).is_some_and(char::is_alphanumeric) && j.is_some_and(|j| !entidad[j])
            };
            let simple = fin - i == 1
                && matches!(piezas[i], Abre("**") | Cierra("**"))
                && comun(adentro)
                && comun(afuera);
            if let (Some(j), Some(c)) = (afuera, letra(afuera))
                && !(simple || entidad[j] || c.is_whitespace() || c.is_ascii_punctuation())
            {
                entidad[j] = true;
                cambio = true;
            }
            i = fin;
        }
    }

    let mut out = String::new();
    let mut renglon = String::new(); // lo escrito desde el inicio del renglón, para reconocer «12.»
    for (pieza, entidad) in piezas.iter().zip(entidad) {
        match *pieza {
            Abre(s) | Cierra(s) => {
                out.push_str(s);
                renglon.push_str(s);
            }
            Letra(SALTO) => {
                out.push_str("\\\n");
                renglon.clear();
            }
            Letra(c) => {
                let protege = match c {
                    '\\' | '*' | '_' | '[' | ']' | '<' | '>' | '#' | '~' | '|' | '&' | '`' => true,
                    '-' | '+' | '=' | ':' => renglon.is_empty(),
                    '.' | ')' => !renglon.is_empty() && renglon.chars().all(|c| c.is_ascii_digit()),
                    _ => false,
                };
                if entidad {
                    out.push_str(&format!("&#{};", u32::from(c)));
                } else {
                    if protege {
                        out.push('\\');
                    }
                    out.push(c);
                }
                renglon.push(c);
            }
        }
    }
    out
}

#[derive(Clone)]
struct Foto {
    doc: Doc,
    ancla: usize,
    cursor: usize,
}

pub struct Editor {
    hoy: Foto,
    atras: Vec<Foto>,
    adelante: Vec<Foto>,
    /// Formato elegido sin selección: se aplica a lo siguiente que se escriba.
    por_escribir: Option<u8>,
    /// Dónde terminó la última letra tecleada: las letras seguidas se deshacen juntas.
    tecleando: Option<usize>,
}

impl Editor {
    pub fn de_markdown(md: &str) -> Option<Self> {
        let hoy = Foto { doc: Doc::de_markdown(md)?, ancla: 0, cursor: 0 };
        Some(Self { hoy, atras: vec![], adelante: vec![], por_escribir: None, tecleando: None })
    }

    pub fn doc(&self) -> &Doc {
        &self.hoy.doc
    }

    pub fn ancla(&self) -> usize {
        self.hoy.ancla
    }

    pub fn cursor(&self) -> usize {
        self.hoy.cursor
    }

    /// Lo seleccionado, en orden.
    pub fn seleccion(&self) -> (usize, usize) {
        (self.hoy.ancla.min(self.hoy.cursor), self.hoy.ancla.max(self.hoy.cursor))
    }

    fn foto(&mut self) {
        if self.atras.len() == FOTOS {
            self.atras.remove(0);
        }
        self.atras.push(self.hoy.clone());
        self.adelante.clear();
        self.tecleando = None;
    }

    pub fn mover(&mut self, ancla: usize, cursor: usize) {
        let texto = self.hoy.doc.texto();
        let ajusta =
            |i: usize| (0..=i.min(texto.len())).rev().find(|i| texto.is_char_boundary(*i)).unwrap_or(0);
        let nuevo = (ajusta(ancla), ajusta(cursor));
        if nuevo != (self.hoy.ancla, self.hoy.cursor) {
            (self.hoy.ancla, self.hoy.cursor) = nuevo;
            self.por_escribir = None;
            self.tecleando = None;
        }
    }

    /// El campo de texto cambió: averigua qué se quitó y qué se puso, y conserva el formato de lo demás.
    pub fn cambio(&mut self, nuevo: &str, cursor: usize) {
        let viejo = &self.hoy.doc.texto;
        if nuevo == viejo {
            return self.mover(cursor, cursor);
        }
        // Lo nuevo termina en el cursor; eso resuelve los casos ambiguos («aa» en «aaa»).
        let tope = nuevo.len().saturating_sub(cursor).min(viejo.len());
        let iguales = |a: &mut dyn Iterator<Item = (char, char)>| -> usize {
            a.take_while(|(x, y)| x == y).map(|(x, _)| x.len_utf8()).sum()
        };
        let mut cola = iguales(&mut viejo.chars().rev().zip(nuevo.chars().rev()));
        while cola > tope || !viejo.is_char_boundary(viejo.len() - cola) {
            cola -= 1;
        }
        let (v, n) = (&viejo[..viejo.len() - cola], &nuevo[..nuevo.len() - cola]);
        let desde = iguales(&mut v.chars().zip(n.chars()));
        let hasta = v.len();
        let puesto: String = n[desde..]
            .replace("\r\n", "\n")
            .chars()
            .map(|c| {
                if c == '\r' {
                    '\n'
                } else if c == '\t' {
                    ' '
                } else {
                    c
                }
            })
            .filter(|c| *c == '\n' || !c.is_control())
            .collect();

        let marca = self.por_escribir.unwrap_or_else(|| self.heredada(desde));
        let una_letra = desde == hasta && puesto.chars().count() == 1;
        if !(una_letra && self.tecleando == Some(desde) && !puesto.contains([' ', '\n'])) {
            self.foto();
        }
        let doc = &mut self.hoy.doc;
        let (r, ini) = (doc.renglon(desde), doc.inicio_de_renglon(desde));
        let vacio = desde == hasta && ini == desde && !doc.texto[desde..].starts_with(|c| c != '\n');
        let mut cursor = desde + puesto.len();
        let atajo = (puesto == " " && desde == hasta && doc.tipos[r] == Tipo::Normal)
            .then(|| atajo(&doc.texto[ini..desde]))
            .flatten();
        if puesto == "\n" && vacio && doc.tipos[r].es_lista() {
            doc.tipos[r] = Tipo::Normal; // Intro en un punto vacío termina la lista
            cursor = desde;
        } else if let Some(tipo) = atajo {
            doc.cambia(ini, desde, "", 0);
            doc.tipos[r] = tipo;
            cursor = ini;
        } else {
            doc.cambia(desde, hasta, &puesto, marca);
        }
        (self.hoy.ancla, self.hoy.cursor) = (cursor, cursor);
        self.por_escribir = None;
        self.tecleando = una_letra.then_some(cursor);
    }

    /// Retroceso al inicio de un título o una lista: vuelve a texto normal. `false` si no aplica.
    pub fn retroceso(&mut self) -> bool {
        let (a, b) = self.seleccion();
        let r = self.hoy.doc.renglon(a);
        if a != b || self.hoy.doc.inicio_de_renglon(a) != a || self.hoy.doc.tipos[r] == Tipo::Normal {
            return false;
        }
        self.foto();
        self.hoy.doc.tipos[r] = Tipo::Normal;
        true
    }

    /// El formato de la letra anterior o, al inicio del renglón, el de la siguiente.
    fn heredada(&self, i: usize) -> u8 {
        let Doc { texto, marcas, .. } = &self.hoy.doc;
        match (texto[..i].chars().next_back(), texto[i..].chars().next()) {
            (Some(c), _) if c != '\n' => marcas[i - 1],
            (_, Some(c)) if c != '\n' => marcas[i],
            _ => 0,
        }
    }

    /// El formato que tiene todo lo seleccionado, o el que tendrá lo que se escriba.
    pub fn marcas(&self) -> u8 {
        let (a, b) = self.seleccion();
        let letras = self.hoy.doc.texto[a..b].char_indices().filter(|(_, c)| !c.is_whitespace());
        letras
            .map(|(i, _)| self.hoy.doc.marcas[a + i])
            .reduce(|x, y| x & y)
            .unwrap_or_else(|| self.por_escribir.unwrap_or_else(|| self.heredada(self.hoy.cursor)))
    }

    pub fn alternar(&mut self, bit: u8) {
        let (a, b) = self.seleccion();
        let marcas = self.marcas();
        if a == b {
            self.por_escribir = Some(marcas ^ bit);
            return;
        }
        self.foto();
        for m in &mut self.hoy.doc.marcas[a..b] {
            *m = if marcas & bit == 0 { *m | bit } else { *m & !bit };
        }
    }

    /// El tipo de los renglones seleccionados, si todos tienen el mismo.
    pub fn tipo(&self) -> Option<Tipo> {
        let (a, b) = self.seleccion();
        let doc = &self.hoy.doc;
        let tipos = &doc.tipos[doc.renglon(a)..=doc.renglon(b)];
        tipos.iter().all(|t| *t == tipos[0]).then_some(tipos[0])
    }

    pub fn alternar_tipo(&mut self, tipo: Tipo) {
        let nuevo = if self.tipo() == Some(tipo) { Tipo::Normal } else { tipo };
        let (a, b) = self.seleccion();
        self.foto();
        let doc = &mut self.hoy.doc;
        let (r, s) = (doc.renglon(a), doc.renglon(b));
        doc.tipos[r..=s].fill(nuevo);
    }

    pub fn deshacer(&mut self) {
        if let Some(foto) = self.atras.pop() {
            self.adelante.push(std::mem::replace(&mut self.hoy, foto));
            (self.por_escribir, self.tecleando) = (None, None);
        }
    }

    pub fn rehacer(&mut self) {
        if let Some(foto) = self.adelante.pop() {
            self.atras.push(std::mem::replace(&mut self.hoy, foto));
            (self.por_escribir, self.tecleando) = (None, None);
        }
    }
}

/// «- », «1. » o «# » al inicio del renglón, como en el editor de Monali.
fn atajo(antes: &str) -> Option<Tipo> {
    match antes {
        "-" | "*" => Some(Tipo::Vineta),
        "1." => Some(Tipo::Numero),
        "#" | "##" | "###" => Some(Tipo::Titulo(antes.len() as u8)),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn editor(md: &str) -> Editor {
        Editor::de_markdown(md).unwrap()
    }

    /// Teclea como lo hace el campo de Slint: manda el texto completo y el cursor.
    fn teclea(e: &mut Editor, letras: &str) {
        for c in letras.chars() {
            let (a, b) = e.seleccion();
            let mut t = e.doc().texto().to_owned();
            t.replace_range(a..b, c.encode_utf8(&mut [0; 4]));
            e.cambio(&t, a + c.len_utf8());
        }
    }

    #[test]
    fn cualquier_documento_va_y_vuelve_por_markdown() {
        // Con los signos que Markdown interpreta y los que usa el español, en cualquier orden.
        let letras: Vec<char> = "ab é1.)-+=#*_\\[]<>~|&`!¡¿?«»—:;\u{2028} \u{a0}😀€".chars().collect();
        let mut semilla = 7u64;
        let mut azar = |n: usize| {
            semilla = semilla.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1_442_695_040_888_963_407);
            (semilla >> 33) as usize % n
        };
        for _ in 0..60_000 {
            let mut doc = Doc::vacio();
            for _ in 0..1 + azar(4) {
                doc.abre_parrafo([Tipo::Normal, Tipo::Titulo(2), Tipo::Vineta, Tipo::Numero][azar(4)]);
                let mut marca = 0;
                for _ in 0..azar(9) {
                    if azar(3) == 0 {
                        marca = azar(4) as u8;
                    }
                    doc.agrega(letras[azar(letras.len())].encode_utf8(&mut [0; 4]), marca);
                }
            }
            let md = doc.a_markdown();
            // Lo que se ve: cada letra con su formato, sin los espacios que Markdown no guarda.
            let visto = |d: &Doc| -> Vec<(Tipo, Vec<(char, u8)>)> {
                d.parrafos()
                    .map(|p| {
                        let l = p.texto.char_indices().filter(|(_, c)| !c.is_whitespace());
                        (p.tipo, l.map(|(i, c)| (c, p.marcas[i])).collect::<Vec<_>>())
                    })
                    .filter(|(t, l)| t.es_lista() || !l.is_empty())
                    .collect()
            };
            // Dos listas iguales separadas solo por renglones vacíos se guardan como una.
            let vuelta = Doc::de_markdown(&md).unwrap_or_else(|| panic!("no se lee: {md:?}"));
            assert_eq!(visto(&vuelta), visto(&doc), "{md:?}");
            assert_eq!(vuelta.a_markdown(), md, "guardar dos veces cambia algo");
        }
    }

    #[test]
    fn lee_y_escribe_una_nota_comun_sin_adornos() {
        let md =
            "## Motivo\n\nRefiere **dormir mejor** y _menos_ tensión.\n\n- uno\n- dos\n\n1. tres\n2. cuatro";
        assert_eq!(editor(md).doc().a_markdown(), md);
        // Lo que escribe TipTap: cursiva con asteriscos y listas con aire.
        assert_eq!(editor("*hola*\n\n- a\n\n- b").doc().a_markdown(), "_hola_\n\n- a\n- b");
    }

    #[test]
    fn no_abre_lo_que_perderia() {
        for md in [
            "| a |\n|---|\n| b |",
            "> cita",
            "- a\n  - b",
            "3. tres",
            "[liga](https://ejemplo.invalid)",
            "~~no~~",
            "`x`",
            "---",
            "- a\n\n  b",
            "- a\n\n* b",
            "```\nx\n```",
            "<div>\nx\n</div>",
        ] {
            assert!(Doc::de_markdown(md).is_none(), "{md}");
        }
    }

    #[test]
    fn negritas_con_y_sin_seleccion() {
        let mut e = editor("La sesión duró más");
        e.mover("La sesión".len(), 3); // de derecha a izquierda
        e.alternar(NEGRITA);
        assert_eq!((e.doc().a_markdown().as_str(), e.marcas()), ("La **sesión** duró más", NEGRITA));
        e.alternar(NEGRITA);
        assert_eq!(e.doc().a_markdown(), "La sesión duró más");
        let fin = e.doc().texto().len();
        e.mover(fin, fin);
        e.alternar(CURSIVA);
        teclea(&mut e, "¡ya!");
        e.alternar(CURSIVA);
        teclea(&mut e, " fin");
        assert_eq!(e.doc().parrafos().next().unwrap().marcas[fin], CURSIVA);
        assert_eq!(Doc::de_markdown(&e.doc().a_markdown()).unwrap(), *e.doc());
    }

    #[test]
    fn borrar_y_escribir_conservan_el_formato_de_lo_demas() {
        let mut e = editor("a **bbb** c");
        e.cambio("a bb c", 3); // se borró una «b» de en medio
        assert_eq!(e.doc().a_markdown(), "a **bb** c");
        teclea(&mut e, "ñ");
        assert_eq!(e.doc().a_markdown(), "a **bñb** c");
        e.cambio("", 0);
        assert_eq!((e.doc().a_markdown().as_str(), e.doc().tipos.len()), ("", 1));
        e.cambio("pegado\r\nen\tdos\u{7}", 15);
        assert_eq!(e.doc().texto(), "pegado\nen dos");
    }

    #[test]
    fn listas_con_el_teclado() {
        let mut e = editor("");
        teclea(&mut e, "- uno\ndos\n\nfuera");
        assert_eq!(e.doc().a_markdown(), "- uno\n- dos\n\nfuera");
        teclea(&mut e, "\n## Plan\nsigue");
        assert_eq!(e.doc().a_markdown(), "- uno\n- dos\n\nfuera\n\n## Plan\n\nsigue");
        e.mover(0, 0);
        assert!(e.retroceso());
        assert!(!e.retroceso());
        assert_eq!(e.doc().tipos[0], Tipo::Normal);
        e.mover(0, 5);
        e.alternar_tipo(Tipo::Numero);
        assert_eq!(e.tipo(), Some(Tipo::Numero));
        assert!(e.doc().a_markdown().starts_with("1. uno\n2. dos\n\n"));
    }

    #[test]
    fn deshace_por_palabras_y_tambien_el_formato() {
        let mut e = editor("");
        teclea(&mut e, "hola mundo");
        e.mover(0, 4);
        e.alternar(NEGRITA);
        assert_eq!(e.doc().a_markdown(), "**hola** mundo");
        for esperado in ["hola mundo", "hola", ""] {
            e.deshacer();
            assert_eq!(e.doc().a_markdown(), esperado);
        }
        e.deshacer(); // ya no hay más: no truena
        for _ in 0..9 {
            e.rehacer();
        }
        assert_eq!(e.doc().a_markdown(), "**hola** mundo");
    }
}
