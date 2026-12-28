//! Markdown de una nota -> árbol que dibuja la plantilla Typst (igual que `frontend/src/pdf/arbol.ts`).
//! El texto viaja siempre como dato: nada de lo escrito se ejecuta.

use pulldown_cmark::{CodeBlockKind, Event, HeadingLevel, Options, Parser, Tag, TagEnd, TextMergeStream};
use serde::Serialize;

#[derive(Debug, Serialize, PartialEq)]
pub struct Nodo {
    t: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    v: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    n: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    c: Option<Vec<Nodo>>,
}

impl Nodo {
    fn texto(t: &'static str, v: &str) -> Self {
        Self { t, v: Some(v.to_owned()), n: None, c: None }
    }
    fn suelto(t: &'static str) -> Self {
        Self { t, v: None, n: None, c: None }
    }
    fn rama(t: &'static str, n: Option<u64>) -> Self {
        Self { t, v: None, n, c: Some(vec![]) }
    }
}

pub(crate) fn eventos(texto: &str) -> Parser<'_> {
    Parser::new_ext(texto, Options::ENABLE_TABLES | Options::ENABLE_STRIKETHROUGH)
}

pub(crate) fn nivel_de(h: HeadingLevel) -> u64 {
    h as u64
}

pub fn arbol(texto: &str) -> Vec<Nodo> {
    // La pila empieza con la raíz; cada etiqueta abre una rama y al cerrarla pasa a su madre.
    let mut pila = vec![Nodo::rama("", None)];
    let mut encabezado = false;
    let meter = |pila: &mut Vec<Nodo>, nodo: Nodo| {
        let Some(Nodo { c: Some(hijos), .. }) = pila.last_mut() else { return };
        // Dos textos seguidos son uno solo, como en markdown-it.
        if let (Some(Nodo { t: "text", v: Some(antes), .. }), "text", Some(v)) =
            (hijos.last_mut(), nodo.t, &nodo.v)
        {
            antes.push_str(v);
        } else {
            hijos.push(nodo);
        }
    };
    for evento in TextMergeStream::new(eventos(texto)) {
        match evento {
            Event::Start(tag) => {
                let rama = match tag {
                    Tag::Paragraph | Tag::HtmlBlock => Nodo::rama("paragraph", None),
                    Tag::Heading { level, .. } => Nodo::rama("heading", Some(nivel_de(level))),
                    Tag::BlockQuote(_) => Nodo::rama("blockquote", None),
                    Tag::CodeBlock(CodeBlockKind::Fenced(_) | CodeBlockKind::Indented) => {
                        Nodo::rama("pre", None)
                    }
                    Tag::List(Some(inicio)) => Nodo::rama("ordered_list", Some(inicio)),
                    Tag::List(None) => Nodo::rama("bullet_list", None),
                    Tag::Item => Nodo::rama("list_item", None),
                    Tag::Table(_) => Nodo::rama("table", None),
                    Tag::TableHead => {
                        encabezado = true;
                        pila.push(Nodo::rama("thead", None));
                        Nodo::rama("tr", None)
                    }
                    Tag::TableRow => Nodo::rama("tr", None),
                    Tag::TableCell => Nodo::rama(if encabezado { "th" } else { "td" }, None),
                    Tag::Emphasis => Nodo::rama("em", None),
                    Tag::Strong => Nodo::rama("strong", None),
                    Tag::Strikethrough => Nodo::rama("s", None),
                    // Las imágenes están apagadas: queda «!» y el texto, como en markdown-it.
                    Tag::Image { .. } => {
                        meter(&mut pila, Nodo::texto("text", "!"));
                        Nodo::rama("link", None)
                    }
                    _ => Nodo::rama("link", None),
                };
                pila.push(rama);
            }
            Event::End(fin) => {
                let Some(mut nodo) = pila.pop() else { continue };
                match fin {
                    TagEnd::CodeBlock => {
                        let codigo: String = nodo.c.iter().flatten().filter_map(|h| h.v.as_deref()).collect();
                        nodo = Nodo::texto("pre", codigo.strip_suffix('\n').unwrap_or(&codigo));
                    }
                    TagEnd::TableHead => {
                        encabezado = false;
                        meter(&mut pila, nodo); // la fila dentro de thead
                        let Some(thead) = pila.pop() else { continue };
                        meter(&mut pila, thead);
                        pila.push(Nodo::rama("tbody", None)); // se cierra con la tabla
                        continue;
                    }
                    TagEnd::Table => {
                        if nodo.c.as_ref().is_some_and(|filas| !filas.is_empty()) {
                            meter(&mut pila, nodo);
                        }
                        let Some(tabla) = pila.pop() else { continue };
                        nodo = tabla;
                    }
                    _ => {}
                }
                meter(&mut pila, nodo);
            }
            Event::Text(t) | Event::Html(t) | Event::InlineHtml(t) => {
                meter(&mut pila, Nodo::texto("text", &t))
            }
            Event::Code(t) => meter(&mut pila, Nodo::texto("code", &t)),
            Event::SoftBreak => meter(&mut pila, Nodo::suelto("space")),
            Event::HardBreak => meter(&mut pila, Nodo::suelto("br")),
            Event::Rule => meter(&mut pila, Nodo::suelto("hr")),
            _ => {}
        }
    }
    pila.swap_remove(0).c.unwrap_or_default()
}
