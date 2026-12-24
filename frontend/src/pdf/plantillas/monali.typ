// Biblioteca común de los PDF de Monali.
// Los datos llegan en /datos.json, armados por src/pdf/datos.ts. Todo texto que viene de ahí
// se inserta como cadena: nunca se evalúa como marcado ni como código.

#let datos = json("/datos.json")
#let tx = datos.textos

#let tinta = rgb("#1f2a2e")
#let suave = rgb("#56656a")
#let linea = rgb("#c9d3d4")
#let titulos = "Fraunces 72pt SemiBold NonWonky"

// Markdown ya convertido en árbol por src/pdf/arbol.ts.
#let md(nodos) = {
  for n in nodos {
    let hijos = if "c" in n { md(n.c) }
    if n.t == "text" { n.v }
    else if n.t == "space" { " " }
    else if n.t == "br" { linebreak() }
    else if n.t == "strong" { strong(hijos) }
    else if n.t == "em" { emph(hijos) }
    else if n.t == "s" { strike(hijos) }
    else if n.t == "code" { raw(n.v) }
    else if n.t == "link" { hijos }
    else if n.t == "paragraph" { block(hijos) }
    else if n.t == "heading" { heading(level: calc.min(n.n + 4, 6), outlined: false, hijos) }
    else if n.t == "bullet_list" { list(..n.c.map(i => md(i.c))) }
    else if n.t == "ordered_list" { enum(start: n.n, ..n.c.map(i => md(i.c))) }
    else if n.t == "blockquote" { quote(block: true, hijos) }
    else if n.t == "pre" { raw(n.v, block: true) }
    else if n.t == "hr" { line(length: 100%, stroke: 0.5pt + linea) }
    else if n.t == "table" {
      let filas = n.c.map(parte => parte.c).flatten()
      let columnas = filas.first().c.len()
      // Una tabla corta no se parte entre páginas.
      block(breakable: false, table(
        columns: columnas,
        stroke: 0.5pt + linea,
        ..filas.map(fila => fila.c.map(celda => {
          let cuerpo = md(celda.c)
          if celda.t == "th" { strong(cuerpo) } else { cuerpo }
        })).flatten(),
      ))
    }
  }
}

#let dato(etiqueta, valor) = (text(fill: suave, etiqueta), valor)

#let ficha(p) = block(breakable: false, {
  heading(level: 2, p.nombre)
  grid(columns: (auto, 1fr), column-gutter: 1.2em, row-gutter: 0.6em,
    ..p.filas.map(f => dato(f.at(0), f.at(1))).flatten())
})

#let seccion(s) = {
  heading(level: 2, s.titulo)
  for b in s.bloques {
    if b.t == "md" { md(b.arbol) }
    else if b.t == "lista" { list(..b.items) }
    else if b.t == "filas" {
      block(breakable: false, grid(columns: (auto, 1fr), column-gutter: 1.2em, row-gutter: 0.6em,
        ..b.filas.map(f => dato(f.at(0), f.at(1))).flatten()))
    }
  }
}

#let huella(sha) = text(size: 8pt, fill: suave, [#tx.hash: #raw(sha)])

#let nota(n) = {
  heading(level: 3, n.titulo)
  block(breakable: false, text(fill: suave, n.meta.join("  ·  ")))
  for campo in n.campos {
    heading(level: 4, campo.etiqueta)
    if "arbol" in campo { md(campo.arbol) } else { block(breakable: false, campo.texto) }
  }
  if n.sha256 != none { huella(n.sha256) }
  if n.anexos.len() > 0 {
    heading(level: 4, tx.anexos)
    for a in n.anexos {
      heading(level: 5, outlined: false, a.titulo)
      md(a.arbol)
    }
  }
}

#let monali(hash: none, cuerpo) = {
  set document(title: datos.titulo, author: datos.profesionista.nombre)
  set text(font: "Atkinson Hyperlegible Next", size: 10.5pt, lang: datos.idioma, fill: tinta)
  set par(leading: 0.7em, spacing: 1.1em)
  set page(
    paper: "us-letter",
    margin: (x: 2.2cm, top: 2.9cm, bottom: 2.6cm),
    header: {
      set text(size: 9pt, fill: suave)
      grid(columns: (1fr, auto), align: horizon,
        // Fase 12e: el logo de la organización, si lo hay, antes de su nombre.
        if datos.at("logo", default: false) {
          box(image("/logo", height: 0.9cm), baseline: 30%) + h(0.5em) + strong(datos.organizacion)
        } else { strong(datos.organizacion) },
        align(right, {
          datos.profesionista.nombre
          if datos.profesionista.cedula != "" { [ · #tx.cedula #datos.profesionista.cedula] }
        }),
      )
      v(-0.4em)
      line(length: 100%, stroke: 0.5pt + linea)
    },
    footer: context {
      set text(size: 8pt, fill: suave)
      line(length: 100%, stroke: 0.5pt + linea)
      v(-0.4em)
      grid(columns: (1fr, auto),
        {
          tx.leyenda
          if hash != none { [ · #tx.hash: #raw(hash)] }
        },
        [#tx.pagina #counter(page).get().first() #tx.de #counter(page).final().first()],
      )
    },
  )
  // Un título nunca queda solo al final de una página: se pega a lo que sigue.
  show heading: set block(sticky: true, above: 1.5em, below: 0.7em)
  show heading: set text(font: titulos, fill: tinta)
  show heading.where(level: 1): set text(size: 20pt)
  show heading.where(level: 2): set text(size: 15pt)
  show heading.where(level: 3): set text(size: 12.5pt)
  show heading.where(level: 4): set text(size: 10.5pt, font: "Atkinson Hyperlegible Next", weight: "bold")
  show heading.where(level: 5): set text(size: 10.5pt, font: "Atkinson Hyperlegible Next", weight: "bold")
  show heading.where(level: 6): set text(size: 10.5pt, font: "Atkinson Hyperlegible Next", style: "italic")

  heading(level: 1, datos.titulo)
  text(fill: suave, datos.generado)
  cuerpo
}
