//! Dónde va cada letra del editor: parte los párrafos en renglones y ubica cursor y selección.
//!
//! `parley` es el motor de texto de Slint: mide igual que los `Text` con que se dibuja el resultado.

use std::sync::Arc;

use monali_nucleo::editor::{CURSIVA, Doc, NEGRITA, Parrafo, SALTO, Tipo};
use parley::fontique::Blob;
use parley::{
    Affinity, Cursor, FontContext, FontFamily, FontStyle, FontWeight, Layout, LayoutContext, LineHeight,
    Selection, StyleProperty,
};

const TEXTO: f32 = 17.0;
const SANGRIA: f32 = 30.0;
const RENGLON: f32 = 1.45;

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Rect {
    pub x: f32,
    pub y: f32,
    pub ancho: f32,
    pub alto: f32,
}

/// Un tramo de letras con el mismo formato, en un solo renglón.
pub struct Tramo {
    pub sitio: Rect,
    pub texto: String,
    pub tamano: f32,
    pub marcas: u8,
    pub titulo: bool,
}

struct Bloque {
    texto: String,
    marcas: Vec<u8>,
    tipo: Tipo,
    numero: usize,
    inicio: usize,
    y: f32,
    forma: Layout<()>,
}

impl Bloque {
    fn sangria(&self) -> f32 {
        if matches!(self.tipo, Tipo::Vineta | Tipo::Numero) { SANGRIA } else { 0.0 }
    }

    fn fin(&self) -> usize {
        self.inicio + self.texto.len()
    }

    fn abajo(&self) -> f32 {
        self.y + self.forma.height()
    }

    fn igual(&self, p: &Parrafo) -> bool {
        self.tipo == p.tipo && self.texto == p.texto && self.marcas == p.marcas
    }
}

pub struct Lienzo {
    fuentes: FontContext,
    trazo: LayoutContext<()>,
    ancho: f32,
    bloques: Vec<Bloque>,
    /// Columna que se conserva al subir y bajar por renglones cortos.
    columna: Option<(usize, f32)>,
}

fn tamano(tipo: Tipo) -> f32 {
    match tipo {
        Tipo::Titulo(1) => 26.0,
        Tipo::Titulo(2) => 22.0,
        Tipo::Titulo(_) => 19.0,
        _ => TEXTO,
    }
}

impl Lienzo {
    pub fn nuevo() -> Self {
        let mut fuentes = FontContext::new();
        macro_rules! fuente {
            ($($archivo:literal),*) => { $(
                let bytes = include_bytes!(concat!("../../../frontend/src/pdf/fuentes/", $archivo));
                fuentes.collection.register_fonts(Blob::new(Arc::new(bytes)), None);
            )* };
        }
        fuente!(
            "AtkinsonHyperlegibleNext-Regular.ttf",
            "AtkinsonHyperlegibleNext-Bold.ttf",
            "AtkinsonHyperlegibleNext-Italic.ttf",
            "AtkinsonHyperlegibleNext-BoldItalic.ttf",
            "Fraunces-SemiBold.ttf"
        );
        Self { fuentes, trazo: LayoutContext::new(), ancho: 600.0, bloques: vec![], columna: None }
    }

    /// Acomoda el documento. Solo vuelve a medir los párrafos que cambiaron.
    pub fn acomodar(&mut self, doc: &Doc, ancho: f32) {
        let mut viejos = std::mem::take(&mut self.bloques);
        if ancho != self.ancho {
            viejos.clear();
            self.ancho = ancho;
        }
        let parrafos: Vec<_> = doc.parrafos().collect();
        let iguales = viejos.iter().zip(&parrafos).take_while(|(b, p)| b.igual(p)).count();
        let resto = viejos.len().min(parrafos.len()) - iguales;
        let cola = viejos.iter().rev().zip(parrafos.iter().rev());
        let cola = cola.take(resto).take_while(|(b, p)| b.igual(p)).count();
        let mut finales = viejos.split_off(viejos.len() - cola);
        viejos.truncate(iguales);
        for p in &parrafos[iguales..parrafos.len() - cola] {
            let forma = self.medir(p);
            let (texto, marcas) = (p.texto.to_owned(), p.marcas.to_vec());
            viejos.push(Bloque { texto, marcas, tipo: p.tipo, numero: 0, inicio: 0, y: 0.0, forma });
        }
        viejos.append(&mut finales);

        let (mut y, mut antes) = (0.0, None);
        for (b, p) in viejos.iter_mut().zip(&parrafos) {
            y += match (antes, p.tipo) {
                (None, _) => 0.0,
                (_, Tipo::Titulo(_)) => 18.0,
                (Some(a), t) if a == t && t != Tipo::Normal => 3.0,
                _ => 9.0,
            };
            (b.inicio, b.numero, b.y) = (p.inicio, p.numero, y);
            y = b.abajo();
            antes = Some(p.tipo);
        }
        self.bloques = viejos;
    }

    fn medir(&mut self, p: &Parrafo) -> Layout<()> {
        let titulo = matches!(p.tipo, Tipo::Titulo(_));
        let lista = matches!(p.tipo, Tipo::Vineta | Tipo::Numero);
        let mut b = self.trazo.ranged_builder(&mut self.fuentes, p.texto, 1.0, false);
        let familia = if titulo { "Fraunces" } else { "Atkinson Hyperlegible Next" };
        b.push_default(FontFamily::from(familia));
        b.push_default(StyleProperty::FontSize(tamano(p.tipo)));
        b.push_default(LineHeight::FontSizeRelative(RENGLON));
        if titulo {
            b.push_default(StyleProperty::FontWeight(FontWeight::SEMI_BOLD));
        } else {
            for (rango, marcas) in tramos(p.marcas, 0..p.texto.len()) {
                if marcas & NEGRITA != 0 {
                    b.push(StyleProperty::FontWeight(FontWeight::BOLD), rango.clone());
                }
                if marcas & CURSIVA != 0 {
                    b.push(StyleProperty::FontStyle(FontStyle::Italic), rango);
                }
            }
        }
        let mut forma = b.build(p.texto);
        forma.break_all_lines(Some((self.ancho - if lista { SANGRIA } else { 0.0 }).max(40.0)));
        forma
    }

    pub fn alto(&self) -> f32 {
        self.bloques.last().map_or(0.0, Bloque::abajo)
    }

    /// Lo que se dibuja entre dos alturas, con viñetas y números.
    pub fn tramos(&self, desde: f32, hasta: f32) -> Vec<Tramo> {
        let mut out = vec![];
        for b in self.bloques.iter().filter(|b| b.abajo() >= desde && b.y <= hasta) {
            let (tamano, titulo) = (tamano(b.tipo), matches!(b.tipo, Tipo::Titulo(_)));
            for (i, linea) in b.forma.lines().enumerate() {
                let (m, rango) = (linea.metrics(), linea.text_range());
                let y = b.y + m.block_min_coord;
                if i == 0 && b.sangria() > 0.0 {
                    let texto = if b.tipo == Tipo::Numero { format!("{}.", b.numero) } else { "•".into() };
                    let sitio = Rect { x: 4.0, y, ancho: SANGRIA, alto: m.line_height };
                    out.push(Tramo { sitio, texto, tamano, marcas: 0, titulo: false });
                }
                if y + m.line_height < desde || y > hasta {
                    continue;
                }
                // shortcut: solo escritura de izquierda a derecha; cambiar si se traduce al árabe o hebreo
                // Un renglón vacío dice medir una letra que no existe.
                let rango = rango.start.min(b.texto.len())..rango.end.min(b.texto.len());
                for (r, marcas) in tramos(&b.marcas, rango) {
                    let texto = b.texto[r.clone()].trim_end_matches(SALTO).to_owned();
                    let x = Cursor::from_byte_index(&b.forma, r.start, Affinity::Downstream);
                    let x = x.geometry(&b.forma, 0.0).x0 as f32 + b.sangria();
                    let sitio = Rect { x, y, ancho: 0.0, alto: m.line_height };
                    out.push(Tramo { sitio, texto, tamano, marcas, titulo });
                }
            }
        }
        out
    }

    fn bloque(&self, i: usize) -> usize {
        self.bloques.partition_point(|b| b.fin() < i).min(self.bloques.len().saturating_sub(1))
    }

    pub fn cursor(&self, i: usize) -> Rect {
        let Some(b) = self.bloques.get(self.bloque(i)) else { return Rect::default() };
        let c = Cursor::from_byte_index(&b.forma, i - b.inicio, Affinity::Downstream);
        let g = c.geometry(&b.forma, 2.0);
        Rect { x: g.x0 as f32 + b.sangria(), y: g.y0 as f32 + b.y, ancho: 2.0, alto: (g.y1 - g.y0) as f32 }
    }

    pub fn seleccion(&self, desde: usize, hasta: usize) -> Vec<Rect> {
        let mut out = vec![];
        if desde == hasta {
            return out;
        }
        for b in self.bloques.iter().filter(|b| b.inicio <= hasta && b.fin() >= desde) {
            let c = |i: usize| Cursor::from_byte_index(&b.forma, i, Affinity::Downstream);
            let (a, z) = (desde.max(b.inicio) - b.inicio, hasta.min(b.fin()) - b.inicio);
            let sitio = |x: f64, y: f64, ancho: f64, alto: f64| Rect {
                x: x as f32 + b.sangria(),
                y: y as f32 + b.y,
                ancho: ancho as f32,
                alto: alto as f32,
            };
            Selection::new(c(a), c(z)).geometry_with(&b.forma, |g, _| {
                out.push(sitio(g.x0, g.y0, g.x1 - g.x0, g.y1 - g.y0));
            });
            if hasta > b.fin() {
                // El salto de párrafo también está seleccionado: que se vea, aun en un renglón vacío.
                let g = c(b.texto.len()).geometry(&b.forma, 0.0);
                out.push(sitio(g.x0, g.y0, 6.0, g.y1 - g.y0));
            }
        }
        out
    }

    /// La posición del texto más cercana a un punto.
    pub fn en(&self, x: f32, y: f32) -> usize {
        self.sobre(y).map_or(0, |b| b.inicio + Cursor::from_point(&b.forma, x - b.sangria(), y - b.y).index())
    }

    pub fn palabra(&self, x: f32, y: f32) -> (usize, usize) {
        self.sobre(y).map_or((0, 0), |b| {
            let r = Selection::word_from_point(&b.forma, x - b.sangria(), y - b.y).text_range();
            (b.inicio + r.start, b.inicio + r.end)
        })
    }

    pub fn parrafo(&self, i: usize) -> (usize, usize) {
        self.bloques.get(self.bloque(i)).map_or((0, 0), |b| (b.inicio, b.fin()))
    }

    fn sobre(&self, y: f32) -> Option<&Bloque> {
        self.bloques.iter().find(|b| y < b.abajo() + 4.0).or(self.bloques.last())
    }

    /// Sube o baja `salto` pixeles desde el cursor (o un renglón, si es ±1) y conserva la columna.
    pub fn vertical(&mut self, i: usize, salto: f32) -> usize {
        let c = self.cursor(i);
        let x = self.columna.filter(|(de, _)| *de == i).map_or(c.x, |(_, x)| x);
        let ultimo = self.bloques.last().map_or(0, Bloque::fin);
        let destino = if salto.abs() > 1.0 {
            self.en(x, (c.y + c.alto / 2.0 + salto).clamp(0.0, self.alto()))
        } else {
            let medio = c.y + c.alto / 2.0;
            let lineas = self.bloques.iter().flat_map(|b| {
                b.forma.lines().map(|l| b.y + l.metrics().block_min_coord + l.metrics().line_height / 2.0)
            });
            let otra = if salto < 0.0 {
                lineas.take_while(|y| *y < medio - 1.0).last()
            } else {
                lineas.into_iter().find(|y| *y > medio + 1.0)
            };
            match otra {
                Some(y) => self.en(x, y),
                None if salto < 0.0 => 0,
                None => ultimo,
            }
        };
        self.columna = Some((destino, x));
        destino
    }

    /// Inicio o fin del renglón que se ve.
    pub fn orilla(&self, i: usize, fin: bool) -> usize {
        let Some(b) = self.bloques.get(self.bloque(i)) else { return 0 };
        let s = Selection::from_byte_index(&b.forma, i - b.inicio, Affinity::Downstream);
        let s = if fin { s.line_end(&b.forma, false) } else { s.line_start(&b.forma, false) };
        let mut j = s.focus().index();
        // El fin de un renglón partido es el mismo punto que el inicio del siguiente: queda antes del espacio.
        if fin && j < b.texto.len() && j > 0 && self.cursor(b.inicio + j).y > self.cursor(i).y {
            j = b.texto[..j].char_indices().next_back().map_or(0, |(n, _)| n);
        }
        b.inicio + j
    }
}

/// Parte un rango donde cambia el formato.
fn tramos(marcas: &[u8], rango: std::ops::Range<usize>) -> Vec<(std::ops::Range<usize>, u8)> {
    let mut i = rango.start;
    let trozos = marcas[rango].chunk_by(|a, b| a == b);
    trozos
        .map(|t| {
            i += t.len();
            (i - t.len()..i, t[0])
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lienzo(md: &str, ancho: f32) -> (Lienzo, Doc) {
        let doc = Doc::de_markdown(md).unwrap();
        let mut l = Lienzo::nuevo();
        l.acomodar(&doc, ancho);
        (l, doc)
    }

    #[test]
    fn cada_posicion_se_encuentra_en_su_lugar() {
        let md = "## Título\n\nUna **sesión larga** con _acentos_: ñandú, pingüino y más.\n\n- uno\n- dos";
        let (l, doc) = lienzo(md, 180.0);
        for (i, _) in doc.texto().char_indices() {
            let c = l.cursor(i);
            assert_eq!(l.en(c.x + 0.5, c.y + c.alto / 2.0), i);
        }
        let dibujado: String = l.tramos(0.0, l.alto()).iter().map(|t| t.texto.as_str()).collect();
        assert_eq!(dibujado, doc.texto().replace("\nuno", "•uno").replace("\ndos", "•dos").replace('\n', ""));
    }

    #[test]
    fn reusar_parrafos_da_lo_mismo_que_empezar_de_cero() {
        let notas =
            ["a\n\nb\n\nc", "a\n\nb **b**\n\nc", "c", "- a\n- b\n- c", "1. a\n2. b", "", "a\n\na\n\na"];
        let (mut l, _) = lienzo("", 200.0);
        for md in notas {
            let (nuevo, doc) = lienzo(md, 200.0);
            l.acomodar(&doc, 200.0);
            let ve =
                |l: &Lienzo| l.tramos(0.0, 999.0).into_iter().map(|t| (t.texto, t.sitio)).collect::<Vec<_>>();
            assert_eq!(ve(&l), ve(&nuevo), "{md}");
        }
    }

    #[test]
    fn subir_bajar_y_orillas() {
        let (mut l, doc) = lienzo("un renglón largo\n\nab\n\notro renglón largo", 900.0);
        let (abajo, arriba) = (1.0, -1.0);
        let i = 10;
        let corto = l.vertical(i, abajo);
        assert_eq!(corto, l.parrafo(corto).1); // cae al final de «ab»
        let j = l.vertical(corto, abajo);
        assert!((l.cursor(j).x - l.cursor(i).x).abs() < 10.0, "conserva la columna");
        assert_eq!(l.vertical(j, abajo), doc.texto().len());
        assert_eq!(l.vertical(3, arriba), 0);

        let (l, doc) = lienzo("palabras que no caben en un solo renglón angosto", 120.0);
        let fin = l.orilla(2, true);
        assert_eq!((l.orilla(2, false), l.cursor(fin).y), (0, l.cursor(0).y));
        assert!(fin > 5 && fin < doc.texto().len());
        assert_eq!(l.seleccion(0, doc.texto().len()).len(), l.bloques[0].forma.len());
    }
}
