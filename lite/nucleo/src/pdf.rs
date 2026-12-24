//! PDF con las mismas plantillas Typst y fuentes que Monali (`frontend/src/pdf`).
//! Nada sale a internet ni se lee del equipo: plantillas y fuentes van dentro del programa.

use std::sync::LazyLock;

use typst::diag::{FileError, FileResult};
use typst::foundations::{Bytes, Datetime, Duration};
use typst::syntax::{FileId, RootedPath, Source, VirtualPath, VirtualRoot};
use typst::text::{Font, FontBook};
use typst::utils::LazyHash;
use typst::{Library, LibraryExt, World};
use typst_layout::PagedDocument;

use crate::{Error, Resultado};

macro_rules! de_monali {
    ($ruta:literal) => {
        concat!(env!("CARGO_MANIFEST_DIR"), "/../../frontend/src/pdf/", $ruta)
    };
}

const COMUN: &str = include_str!(de_monali!("plantillas/monali.typ"));

#[derive(Clone, Copy)]
pub enum Plantilla {
    Nota,
    Expediente,
    Recibo,
    /// La llave de recuperación; es de Lite.
    Kit,
}

impl Plantilla {
    fn fuente(self) -> &'static str {
        match self {
            Self::Nota => include_str!(de_monali!("plantillas/nota.typ")),
            Self::Expediente => include_str!(de_monali!("plantillas/expediente.typ")),
            Self::Recibo => include_str!(de_monali!("plantillas/recibo.typ")),
            Self::Kit => include_str!("../plantillas/kit.typ"),
        }
    }
}

static FUENTES: LazyLock<Vec<Font>> = LazyLock::new(|| {
    let archivos: [&'static [u8]; 5] = [
        include_bytes!(de_monali!("fuentes/AtkinsonHyperlegibleNext-Regular.ttf")),
        include_bytes!(de_monali!("fuentes/AtkinsonHyperlegibleNext-Bold.ttf")),
        include_bytes!(de_monali!("fuentes/AtkinsonHyperlegibleNext-Italic.ttf")),
        include_bytes!(de_monali!("fuentes/AtkinsonHyperlegibleNext-BoldItalic.ttf")),
        include_bytes!(de_monali!("fuentes/Fraunces-SemiBold.ttf")),
    ];
    archivos.into_iter().flat_map(|a| Font::iter(Bytes::new(a))).collect()
});

struct Mundo {
    biblioteca: LazyHash<Library>,
    libro: LazyHash<FontBook>,
    principal: Source,
    comun: Source,
    datos: (FileId, Bytes),
}

fn archivo(ruta: &str) -> Resultado<FileId> {
    let ruta = VirtualPath::new(ruta).map_err(|e| Error::Pdf(format!("{e:?}")))?;
    Ok(RootedPath::new(VirtualRoot::Project, ruta).intern())
}

impl World for Mundo {
    fn library(&self) -> &LazyHash<Library> {
        &self.biblioteca
    }
    fn book(&self) -> &LazyHash<FontBook> {
        &self.libro
    }
    fn main(&self) -> FileId {
        self.principal.id()
    }
    fn source(&self, id: FileId) -> FileResult<Source> {
        [&self.principal, &self.comun]
            .into_iter()
            .find(|s| s.id() == id)
            .cloned()
            .ok_or(FileError::AccessDenied)
    }
    fn file(&self, id: FileId) -> FileResult<Bytes> {
        if id == self.datos.0 { Ok(self.datos.1.clone()) } else { Err(FileError::AccessDenied) }
    }
    fn font(&self, indice: usize) -> Option<Font> {
        FUENTES.get(indice).cloned()
    }
    fn today(&self, _: Option<Duration>) -> Option<Datetime> {
        None // la fecha viene ya escrita en los datos
    }
}

/// `datos`: lo mismo que arma `frontend/src/pdf/datos.ts`.
pub fn crear(plantilla: Plantilla, datos: &serde_json::Value) -> Resultado<Vec<u8>> {
    let json = serde_json::to_vec(datos).map_err(|e| Error::Pdf(e.to_string()))?;
    let mundo = Mundo {
        biblioteca: LazyHash::new(Library::default()),
        libro: LazyHash::new(FontBook::from_fonts(FUENTES.iter())),
        principal: Source::new(archivo("/main.typ")?, plantilla.fuente().to_owned()),
        comun: Source::new(archivo("/monali.typ")?, COMUN.to_owned()),
        datos: (archivo("/datos.json")?, Bytes::new(json)),
    };
    let falla = |e| Error::Pdf(format!("{e:?}"));
    let documento: PagedDocument = typst::compile(&mundo).output.map_err(falla)?;
    let pdf = typst_pdf::pdf(&documento, &typst_pdf::PdfOptions::default()).map_err(falla);
    // Typst guarda lo ya compilado: sin esto, el texto de la nota se quedaría en memoria.
    typst::comemo::evict(0);
    pdf
}
