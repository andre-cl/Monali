//! Lógica de Monali Lite, sin interfaz.

pub mod agenda;
pub mod base;
pub mod clave;
pub mod contenido;
pub mod editor;
pub mod ejemplo;
pub mod expediente;
pub mod identidad;
pub mod llaves;
pub mod markdown;
pub mod paquete;
pub mod pdf;
pub mod plantilla;
#[cfg(test)]
mod pruebas;
pub mod recuperacion;
pub mod sobre;
mod sodio;

/// Todo lo que puede fallar. La interfaz traduce `codigo()`; aquí no hay textos visibles.
#[derive(Debug)]
pub enum Error {
    /// Mismos códigos estables que `CryptoError` en Python y TypeScript.
    Cripto(&'static str),
    /// Un archivo `.monali` que no abre. Al leer: `formato`, `version`, `frase` o `alterado`, los
    /// códigos de Monali; al escribir: `repetida` o `json`.
    Paquete(&'static str),
    /// El paquete abre, pero esta parte trae algo que Lite no sabe leer. Solo dice cuál parte: el
    /// detalle podría llevar datos de una persona.
    Contenido(&'static str),
    Base(rusqlite::Error),
    Archivo(std::io::Error),
    Pdf(String),
    /// Otra ventana de Monali Lite ya tiene abierta esta carpeta.
    EnUso,
    YaExiste,
    SinCuenta,
    ClaveCorta,
    /// Se adivina con pocos intentos.
    ClaveDebil,
    NoCoincide,
}

impl Error {
    pub fn codigo(&self) -> &'static str {
        match self {
            Self::Cripto(codigo) | Self::Paquete(codigo) => codigo,
            Self::Contenido(_) => "contenido",
            Self::Base(_) => "base",
            Self::Archivo(_) => "archivo",
            Self::Pdf(_) => "pdf",
            Self::EnUso => "en_uso",
            Self::YaExiste => "ya_existe",
            Self::SinCuenta => "sin_cuenta",
            Self::ClaveCorta => "clave_corta",
            Self::ClaveDebil => "clave_debil",
            Self::NoCoincide => "no_coincide",
        }
    }
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.codigo())
    }
}

impl std::error::Error for Error {}

impl From<rusqlite::Error> for Error {
    fn from(e: rusqlite::Error) -> Self {
        Self::Base(e)
    }
}

impl From<std::io::Error> for Error {
    fn from(e: std::io::Error) -> Self {
        Self::Archivo(e)
    }
}

pub type Resultado<T> = Result<T, Error>;
