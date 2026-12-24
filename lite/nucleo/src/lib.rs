//! Lógica de Monali Lite, sin interfaz.

mod adivinar;
pub mod adjuntos;
pub mod agenda;
pub mod base;
pub mod bitacora;
pub mod cie;
pub mod citas;
pub mod clave;
pub mod contenido;
#[cfg(test)]
mod cortes;
pub mod dinero;
mod disco;
pub mod editor;
pub mod ejemplo;
mod esquema;
pub mod expediente;
pub mod finanzas;
pub mod horario;
pub mod identidad;
pub mod llaves;
pub mod markdown;
pub mod notas;
pub mod pacientes;
pub mod pagos;
pub mod pais;
pub mod paquete;
pub mod pdf;
pub mod perfil;
pub mod plantilla;
pub mod plantillas;
#[cfg(test)]
mod pruebas;
pub mod recuperacion;
pub mod respaldo;
pub mod secciones;
pub mod servicios;
pub mod sobre;
mod sodio;
pub mod tareas;
pub mod testigo;
mod tipos;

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
    /// Un dato no es válido, o no se puede hacer eso con él; el código dice cuál.
    Dato(&'static str),
    /// El paciente o el expediente no existe, o está bloqueado: se responde lo mismo.
    NoEsta,
    /// La base la escribió una versión más nueva de Lite. No se toca.
    MasNueva,
    /// El archivo no es una base de Lite, o es del prototipo. No se toca.
    BaseAjena,
    /// Las relaciones de la base no cuadran después de migrar; no se guardó el cambio.
    Alterada,
    /// No está la carpeta de los respaldos.
    SinCarpeta,
    /// Un respaldo que no abre: `formato`, `version` o `danado`.
    Respaldo(&'static str),
    /// El CSV de la CIE-10 trae un error en esta línea, o no tiene las columnas (0).
    Cie(u64),
    /// Una plantilla que no es válida: por qué, y en cuál de sus campos (desde 1; 0, en ninguno en especial).
    Plantilla(&'static str, u32),
    /// No se agendó ninguna cita de la serie: en estas fechas no se puede, y por qué.
    Serie(Vec<(jiff::civil::Date, &'static str)>),
    /// A una nota le falta este campo de su plantilla, o su valor no es válido.
    Campo(String),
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
            Self::Dato(campo) => campo,
            Self::Plantilla(codigo, _) => codigo,
            Self::Serie(_) => "serie",
            Self::Campo(_) => "nota_campo",
            Self::NoEsta => "no_esta",
            Self::MasNueva => "mas_nueva",
            Self::BaseAjena => "base_ajena",
            Self::Alterada => "alterada",
            Self::SinCarpeta => "sin_carpeta",
            Self::Respaldo("formato") => "respaldo_formato",
            Self::Respaldo("version") => "respaldo_version",
            Self::Respaldo(_) => "respaldo_danado",
            Self::Cie(0) => "cie_columnas",
            Self::Cie(_) => "cie_linea",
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
