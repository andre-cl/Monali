//! Cuántos intentos hacen falta para adivinar una contraseña: el mismo cálculo que hace Monali en el
//! navegador con zxcvbn-ts 4 (MIT; ver `NOTICE`), con sus listas, sus teclados y sus patrones.
//!
//! Se buscan en la contraseña palabras, fechas, repeticiones, secuencias y recorridos del teclado, a
//! cada hallazgo se le calculan sus intentos, y se queda la manera más barata de cubrirla completa.
//! `scripts/lite-claves.mjs` saca de zxcvbn-ts los datos y la muestra que comprueba que dan lo mismo.

use std::collections::{HashMap, HashSet};
use std::ops::Range;
use std::sync::LazyLock;

use serde::Deserialize;
use zeroize::Zeroizing;

/// Más allá no se mide. En unidades de UTF-16, como en el navegador.
const LARGO_MAXIMO: usize = 256;
/// Cuántas veces se puede avanzar en las listas buscando palabras con letras cambiadas.
const PRESUPUESTO: usize = 100_000;

/// Las listas van numeradas como en `datos/palabras.txt`: la de los dados, cinco de palabras y luego las
/// que tienen orden (días, meses, números, colores…).
const DADOS: u8 = 0;
const SECUENCIAS: u8 = 6;
/// Lo que se sabe de la persona. También cuenta como secuencia: nombre y consultorio van juntos.
const CONOCIDAS: u8 = u8::MAX;

static PALABRAS: LazyLock<Indice<'static>> = LazyLock::new(|| {
    let listas = include_str!("../datos/palabras.txt").split("\n\n").zip(0..);
    Indice::nuevo(listas.flat_map(|(lista, n)| (1..).zip(lista.lines()).map(move |(i, p)| (p, n, i))))
});

#[derive(Deserialize)]
struct Teclado {
    /// Un teclado numérico: no tiene mayúsculas.
    pad: bool,
    /// Las vecinas de cada tecla, siempre en las mismas direcciones: la normal y la de mayúsculas.
    teclas: HashMap<char, Vec<Option<String>>>,
}

#[derive(Deserialize)]
struct Patrones {
    teclados: Vec<Teclado>,
    cambios: Vec<(char, Vec<String>)>,
}

static PATRONES: LazyLock<Patrones> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../datos/patrones.json")).expect("va dentro del programa")
});

/// Lo que se escribe en vez de una letra, y esa letra. Primero lo más largo.
static CAMBIOS: LazyLock<Vec<(Vec<char>, char)>> = LazyLock::new(|| {
    let mut grupos: Vec<(&String, Vec<char>)> = vec![];
    for (letra, cambios) in &PATRONES.cambios {
        for cambio in cambios {
            match grupos.iter_mut().find(|(c, _)| *c == cambio) {
                Some((_, letras)) => letras.push(*letra),
                None => grupos.push((cambio, vec![*letra])),
            }
        }
    }
    grupos.sort_by_key(|(cambio, _)| std::cmp::Reverse(cambio.len()));
    grupos.iter().flat_map(|(c, letras)| letras.iter().map(|l| (c.chars().collect(), *l))).collect()
});

/// `conocidas`: lo que otra persona sabe de quien la escribe. `anio`: el año en curso.
pub(crate) fn intentos(clave: &str, conocidas: &[&str], anio: i32) -> f64 {
    let mut unidades = 0;
    let cabe = |c: &char| {
        unidades += c.len_utf16();
        unidades <= LARGO_MAXIMO
    };
    let clave = Zeroizing::new(clave.chars().take_while(cabe).collect::<Vec<char>>());
    let conocidas: Vec<String> = conocidas.iter().map(|c| c.chars().map(minuscula).collect()).collect();
    let conocidas = (1..).zip(&conocidas).map(|(i, c)| (c.as_str(), CONOCIDAS, i));
    Medidor { conocidas: Indice::nuevo(conocidas), anio }.medir(&clave)
}

/// Sin cambiar cuántas letras son: «İ» es la única cuya minúscula ocupa dos.
fn minuscula(c: char) -> char {
    c.to_lowercase().next().unwrap_or(c)
}

/// Las palabras en orden alfabético, con su lista y su lugar en ella.
struct Indice<'a>(Vec<(&'a str, u8, u32)>);

impl<'a> Indice<'a> {
    fn nuevo(entradas: impl Iterator<Item = (&'a str, u8, u32)>) -> Self {
        let mut entradas: Vec<_> = entradas.collect();
        entradas.sort_unstable();
        // Repetida en una lista vale su último lugar.
        entradas.dedup_by(|sobra, queda| {
            let igual = (sobra.0, sobra.1) == (queda.0, queda.1);
            if igual {
                queda.2 = sobra.2;
            }
            igual
        });
        Self(entradas)
    }

    /// De `rango`, donde todas empiezan con los mismos `n` bytes, las que siguen con `c`.
    fn seguir(&self, rango: &Range<usize>, n: usize, c: char) -> Range<usize> {
        let mut bytes = [0; 4];
        let c = c.encode_utf8(&mut bytes).as_bytes();
        let parte = &self.0[rango.clone()];
        let desde = parte.partition_point(|(p, ..)| &p.as_bytes()[n..] < c);
        let cuantas = parte[desde..].partition_point(|(p, ..)| p.as_bytes()[n..].starts_with(c));
        rango.start + desde..rango.start + desde + cuantas
    }

    /// De `rango`, donde todas empiezan con los mismos `n` bytes, las que terminan ahí.
    fn exactas(&self, rango: &Range<usize>, n: usize) -> &[(&'a str, u8, u32)] {
        let parte = &self.0[rango.clone()];
        &parte[..parte.partition_point(|(p, ..)| p.len() == n)]
    }
}

/// Las palabras que empiezan con lo que se lleva leído.
struct Prefijo {
    bytes: usize,
    palabras: Range<usize>,
    conocidas: Range<usize>,
}

impl Prefijo {
    fn vacio(&self) -> bool {
        self.palabras.is_empty() && self.conocidas.is_empty()
    }
}

/// Una parte de la contraseña que se adivina de corrido: `[i, fin)`.
struct Hallazgo {
    i: usize,
    fin: usize,
    intentos: f64,
    /// Si es una palabra que puede ir en una secuencia: al revés, con letras cambiadas y su lugar.
    orden: Option<(bool, bool, u32)>,
}

impl Hallazgo {
    fn nuevo(i: usize, fin: usize, intentos: f64) -> Self {
        Self { i, fin, intentos, orden: None }
    }
}

struct Medidor<'a> {
    conocidas: Indice<'a>,
    anio: i32,
}

impl Medidor<'_> {
    fn medir(&self, clave: &[char]) -> f64 {
        let mut hallazgos = self.fechas(clave);
        hallazgos.extend(self.palabras(clave, false));
        Cambiadas::buscar(self, clave, PRESUPUESTO, &mut hallazgos);
        let al_reves = Zeroizing::new(clave.iter().rev().copied().collect::<Vec<char>>());
        hallazgos.extend(self.palabras(&al_reves, true));
        hallazgos.extend(self.anios(clave));
        hallazgos.extend(self.repeticiones(clave));
        hallazgos.extend(secuencias(clave));
        PATRONES.teclados.iter().for_each(|t| t.recorridos(clave, &mut hallazgos));
        hallazgos.extend(separadores(clave));
        palabras_en_orden(clave, &mut hallazgos);
        menos_intentos(clave, hallazgos)
    }

    fn todas(&self) -> Prefijo {
        Prefijo { bytes: 0, palabras: 0..PALABRAS.0.len(), conocidas: 0..self.conocidas.0.len() }
    }

    /// El prefijo con una letra más, y en cuántas listas hubo que buscar.
    fn seguir(&self, p: &Prefijo, c: char) -> (Prefijo, usize) {
        let busquedas = usize::from(!p.palabras.is_empty()) + usize::from(!p.conocidas.is_empty());
        let sigue = Prefijo {
            bytes: p.bytes + c.len_utf8(),
            palabras: PALABRAS.seguir(&p.palabras, p.bytes, c),
            conocidas: self.conocidas.seguir(&p.conocidas, p.bytes, c),
        };
        (sigue, busquedas)
    }

    /// En qué listas está la palabra que se lleva leída, y su lugar en cada una.
    fn exactas(&self, p: &Prefijo) -> impl Iterator<Item = (u8, u32)> {
        let palabras = PALABRAS.exactas(&p.palabras, p.bytes).iter();
        palabras
            .chain(self.conocidas.exactas(&p.conocidas, p.bytes))
            .map(|(_, lista, lugar)| (*lista, *lugar))
    }

    /// `al_reves`: `clave` ya viene volteada, y los lugares se devuelven como en la original.
    fn palabras(&self, clave: &[char], al_reves: bool) -> Vec<Hallazgo> {
        let mut out = vec![];
        for i in 0..clave.len() {
            let mut prefijo = self.todas();
            for (j, c) in clave.iter().enumerate().skip(i) {
                prefijo = self.seguir(&prefijo, minuscula(*c)).0;
                if prefijo.vacio() {
                    break;
                }
                let mut token = Zeroizing::new(clave[i..=j].to_vec());
                let (mut i, mut fin) = (i, j + 1);
                if al_reves {
                    token.reverse();
                    (i, fin) = (clave.len() - fin, clave.len() - i);
                }
                out.extend(
                    self.exactas(&prefijo).map(|(l, n)| de_palabra(i..fin, &token, (l, n), al_reves, &[])),
                );
            }
        }
        out
    }

    fn espacio(&self, anio: i32) -> f64 {
        f64::from((anio - self.anio).abs().max(21))
    }

    fn anios(&self, clave: &[char]) -> Vec<Hallazgo> {
        let (mut out, mut i) = (vec![], 0);
        while i + 4 <= clave.len() {
            match numero(&clave[i..i + 4]) {
                Some(n @ 1900..=2099) => {
                    out.push(Hallazgo::nuevo(i, i + 4, self.espacio(n)));
                    i += 4;
                }
                _ => i += 1,
            }
        }
        out
    }

    /// Día, mes y año en cualquier orden, juntos o con un separador.
    fn fechas(&self, clave: &[char]) -> Vec<Hallazgo> {
        let mut todas = vec![];
        for i in 0..clave.len() {
            for largo in 4..=10.min(clave.len() - i) {
                let token = &clave[i..i + largo];
                let juntas = CORTES
                    .get(largo - 4)
                    .into_iter()
                    .flat_map(|cortes| cortes.iter())
                    .filter_map(|(k, l)| anio_de([&token[..*k], &token[*k..*l], &token[*l..]].map(numero)))
                    .min_by_key(|anio| (anio - self.anio).abs());
                if let Some(anio) = juntas {
                    todas.push(Hallazgo::nuevo(i, i + largo, self.espacio(anio) * 365.0));
                }
                if let Some(anio) = con_separador(token) {
                    todas.push(Hallazgo::nuevo(i, i + largo, self.espacio(anio) * 365.0 * 4.0));
                }
            }
        }
        // Una fecha dentro de otra no aporta nada.
        todas.sort_by_key(|h| (h.i, std::cmp::Reverse(h.fin)));
        let mut hasta = 0;
        todas.retain(|h| {
            let sobresale = h.fin > hasta;
            hasta = hasta.max(h.fin);
            sobresale
        });
        todas
    }

    fn repeticiones(&self, clave: &[char]) -> Vec<Hallazgo> {
        let (mut out, mut i) = (vec![], 0);
        while i < clave.len() {
            // Las letras de lo que se repite desde aquí, y cuánto ocupa con sus copias.
            let repite = |n: &usize| {
                let base = &clave[i..i + n];
                let veces = clave[i..].chunks(*n).take_while(|copia| *copia == base).count();
                (veces > 1 && !base.iter().any(|c| FIN_DE_RENGLON.contains(c))).then_some((*n, n * veces))
            };
            let posibles = 1..=(clave.len() - i) / 2;
            let Some((mut base, mut total)) = posibles.clone().find_map(|n| repite(&n)) else {
                i += 1;
                continue;
            };
            // «aabaab» es dos veces «aab», no dos veces «a»; «aaaa» sí es cuatro veces «a».
            if let Some((larga, cubre)) = posibles.rev().find_map(|n| repite(&n)).filter(|(_, c)| *c > total)
            {
                total = cubre;
                base = (1..=larga)
                    .find(|n| repite(n).is_some_and(|(_, c)| c >= cubre) && cubre % n == 0)
                    .unwrap_or(larga);
            }
            let intentos = self.medir(&clave[i..i + base]) * (total / base) as f64;
            out.push(Hallazgo::nuevo(i, i + total, intentos));
            i += total;
        }
        out
    }
}

const FIN_DE_RENGLON: [char; 4] = ['\n', '\r', '\u{2028}', '\u{2029}'];

/// Dónde se puede cortar una fecha sin separadores, de 4 a 8 números.
const CORTES: [&[(usize, usize)]; 5] = [
    &[(1, 2), (2, 3)],
    &[(1, 3), (2, 3), (2, 4)],
    &[(1, 2), (2, 4), (4, 5)],
    &[(1, 3), (2, 3), (4, 5), (4, 6)],
    &[(2, 4), (4, 6)],
];

fn numero(digitos: &[char]) -> Option<i32> {
    digitos.iter().try_fold(0, |n, c| Some(n * 10 + c.to_digit(10)? as i32))
}

/// `1/2/1990`: el mismo separador las dos veces.
fn con_separador(token: &[char]) -> Option<i32> {
    let s = *token.iter().find(|c| !c.is_ascii_digit())?;
    if !(s.is_whitespace() || "/\\_.-".contains(s)) {
        return None;
    }
    let partes: Vec<_> = token.split(|c| *c == s).collect();
    let [a @ ([_] | [_, _] | [_, _, _] | [_, _, _, _]), b @ ([_] | [_, _]), c] = partes[..] else {
        return None;
    };
    if token.len() < 6 || !(1..=4).contains(&c.len()) {
        return None;
    }
    anio_de([a, b, c].map(numero))
}

/// El año, si los tres números pueden ser una fecha.
fn anio_de(partes: [Option<i32>; 3]) -> Option<i32> {
    let [Some(a), Some(b), Some(c)] = partes else { return None };
    let cuantos = |f: fn(i32) -> bool| [a, b, c].into_iter().filter(|n| f(*n)).count();
    if !(1..=31).contains(&b)
        || cuantos(|n| (100..1000).contains(&n) || n > 2099) > 0
        || cuantos(|n| n > 31) > 1
        || cuantos(|n| n > 12) > 2
        || cuantos(|n| n < 1) > 1
    {
        return None;
    }
    let dia_y_mes = |x: i32, y: i32| {
        let van = |dia, mes| (1..=31).contains(&dia) && (1..=12).contains(&mes);
        van(x, y) || van(y, x)
    };
    for (anio, x, y) in [(c, a, b), (a, b, c)] {
        if anio >= 1000 {
            return dia_y_mes(x, y).then_some(anio);
        }
    }
    let corto = [(c, a, b), (a, b, c)].into_iter().find(|(_, x, y)| dia_y_mes(*x, *y));
    corto.map(|(anio, ..)| if anio > 50 { anio + 1900 } else { anio + 2000 })
}

fn combinaciones(n: usize, k: usize) -> f64 {
    (0..k).fold(1.0, |c, i| c * (n - i) as f64 / (i + 1) as f64)
}

/// De cuántas maneras se combinan `a` letras de un modo y `b` del otro.
fn mezclas(a: usize, b: usize) -> f64 {
    (1..=a.min(b)).map(|k| combinaciones(a + b, k)).sum()
}

fn factorial(n: usize) -> f64 {
    (1..=n).map(|i| i as f64).product()
}

fn de_palabra(
    lugar: Range<usize>,
    token: &[char],
    (lista, puesto): (u8, u32),
    al_reves: bool,
    cambios: &[usize],
) -> Hallazgo {
    let intentos = if lista == DADOS {
        3888.0 // la mitad de 6^5: todas se sacan igual de fácil con cinco dados
    } else {
        let volteada = if al_reves { 2.0 } else { 1.0 };
        f64::from(puesto) * mayusculas(token) * cambiadas(token, cambios) * volteada
    };
    let orden = (lista >= SECUENCIAS).then_some((al_reves, !cambios.is_empty(), puesto));
    Hallazgo { i: lugar.start, fin: lugar.end, intentos, orden }
}

/// Cuántas veces más cuesta por cómo van las mayúsculas.
fn mayusculas(token: &[char]) -> f64 {
    let mayuscula = |c: &char| matches!(c, 'A'..='Z' | '\u{bf}'..='\u{df}');
    let minuscula = |c: &char| matches!(c, 'a'..='z' | '\u{df}'..='\u{ff}');
    let letra = |c: &char| mayuscula(c) || (minuscula(c) && !matches!(c, '÷' | 'ÿ'));
    let letras: Zeroizing<Vec<char>> = Zeroizing::new(token.iter().copied().filter(letra).collect());
    let altas = letras.iter().filter(|c| mayuscula(c)).count();
    if altas == 0 || letras.iter().all(|c| self::minuscula(*c) == *c) {
        return 1.0;
    }
    let bajas = letras.iter().filter(|c| minuscula(c)).count();
    let en_la_orilla = altas == 1
        && letras.len() > 1
        && (letras.first().is_some_and(mayuscula) || letras.last().is_some_and(mayuscula));
    if en_la_orilla || bajas == 0 { 2.0 } else { mezclas(altas, bajas) }
}

/// Cuántas veces más cuesta por las letras cambiadas. `cambios`: lugares en `CAMBIOS`.
fn cambiadas(token: &[char], cambios: &[usize]) -> f64 {
    let token: Zeroizing<Vec<char>> = Zeroizing::new(token.iter().copied().map(minuscula).collect());
    let mut unicos = cambios.to_vec();
    unicos.sort_unstable();
    unicos.dedup();
    let veces = |buscado: &[char]| {
        let (mut i, mut n) = (0, 0);
        while i < token.len() {
            let esta = token[i..].starts_with(buscado);
            n += usize::from(esta);
            i += if esta { buscado.len() } else { 1 };
        }
        n
    };
    let cuesta = |cambio: &usize| {
        let (escrito, letra) = &CAMBIOS[*cambio];
        let (si, no) = (veces(escrito), veces(&[*letra]));
        if si == 0 || no == 0 { 2.0 } else { mezclas(si, no) }
    };
    unicos.iter().map(cuesta).product()
}

/// Busca palabras con letras cambiadas («c0ntr4señ4»). Avanza a la vez en la contraseña y en las listas,
/// y deja un camino en cuanto ninguna palabra empieza así.
struct Cambiadas<'a> {
    medidor: &'a Medidor<'a>,
    clave: &'a [char],
    /// Los que caben en cada lugar de la contraseña.
    posibles: Vec<Vec<usize>>,
    /// Después del último lugar con cambios posibles ya no hay nada que buscar.
    utiles: usize,
    presupuesto: usize,
    hechos: Vec<usize>,
    vistas: HashSet<[usize; 4]>,
    /// Lo que se ha avanzado y hasta dónde se puede con el comienzo de ahora.
    avances: usize,
    limite: usize,
    detenida: bool,
    hallazgos: &'a mut Vec<Hallazgo>,
}

impl<'a> Cambiadas<'a> {
    fn buscar(
        medidor: &'a Medidor<'a>,
        clave: &'a [char],
        presupuesto: usize,
        hallazgos: &'a mut Vec<Hallazgo>,
    ) {
        let bajas = Zeroizing::new(clave.iter().copied().map(minuscula).collect::<Vec<char>>());
        let caben = |i: usize| {
            CAMBIOS.iter().zip(0..).filter(|((c, _), _)| bajas[i..].starts_with(c)).map(|(_, n)| n).collect()
        };
        let posibles: Vec<Vec<usize>> = (0..clave.len()).map(caben).collect();
        let utiles = posibles.iter().rposition(|p| !p.is_empty()).map_or(0, |ultimo| ultimo + 1);
        Self {
            medidor,
            clave,
            posibles,
            utiles,
            presupuesto,
            hechos: vec![],
            vistas: HashSet::new(),
            avances: 0,
            limite: 0,
            detenida: false,
            hallazgos,
        }
        .recorrer();
    }

    /// Una contraseña con puros símbolos se abre en demasiados caminos. A cada comienzo le toca una parte
    /// de lo que queda; lo que sobra es para los que no terminaron, primero los que piden menos.
    fn recorrer(&mut self) {
        let mut mayor = 0;
        let mut faltan = vec![];
        for i in 0..self.utiles {
            let parte = self.presupuesto.saturating_sub(self.avances).div_ceil(self.utiles - i);
            mayor = mayor.max(parte);
            if !self.desde(i, parte) {
                faltan.push(i);
            }
        }
        while !faltan.is_empty() && self.avances < self.presupuesto {
            mayor *= 2;
            faltan.retain(|i| !self.desde(*i, mayor));
        }
    }

    /// Si alcanzó a terminar.
    fn desde(&mut self, i: usize, parte: usize) -> bool {
        self.limite = (self.avances + parte).min(self.presupuesto);
        self.detenida = false;
        self.caminar(i, i, &self.medidor.todas());
        !self.detenida
    }

    fn caminar(&mut self, i: usize, aqui: usize, prefijo: &Prefijo) {
        if !self.hechos.is_empty() {
            self.anotar(i, aqui, prefijo);
        }
        if aqui == self.clave.len() || (self.hechos.is_empty() && aqui >= self.utiles) {
            return;
        }
        for n in self.posibles[aqui].clone() {
            let (escrito, letra) = &CAMBIOS[n];
            if let Some(sigue) = self.seguir(prefijo, *letra) {
                self.hechos.push(n);
                self.caminar(i, aqui + escrito.len(), &sigue);
                self.hechos.pop();
            }
        }
        if let Some(sigue) = self.seguir(prefijo, minuscula(self.clave[aqui])) {
            self.caminar(i, aqui + 1, &sigue);
        }
    }

    fn seguir(&mut self, prefijo: &Prefijo, c: char) -> Option<Prefijo> {
        if self.avances >= self.limite {
            self.detenida = true;
            return None;
        }
        let (sigue, busquedas) = self.medidor.seguir(prefijo, c);
        self.avances += busquedas;
        (!sigue.vacio()).then_some(sigue)
    }

    fn anotar(&mut self, i: usize, fin: usize, p: &Prefijo) {
        let mut exactas = self.medidor.exactas(p).peekable();
        // Una sola letra no cuenta: «1» sería «i» y «4» sería «a». Y a cada palabra se llega una vez.
        if exactas.peek().is_none()
            || !self.vistas.insert([i, fin, p.palabras.start, p.conocidas.start])
            || fin - i < 2
        {
            return;
        }
        let token = &self.clave[i..fin];
        self.hallazgos.extend(exactas.map(|palabra| de_palabra(i..fin, token, palabra, false, &self.hechos)));
    }
}

/// `abcdef`, `97531`: siempre la misma distancia entre una letra y la que sigue.
fn secuencias(clave: &[char]) -> Vec<Hallazgo> {
    let paso = |k: usize| clave[k + 1] as i64 - clave[k] as i64;
    let (mut out, mut i) = (vec![], 0);
    while i + 1 < clave.len() {
        let salto = paso(i);
        let mut ultima = i + 1;
        while ultima + 1 < clave.len() && paso(ultima) == salto {
            ultima += 1;
        }
        let largo = ultima + 1 - i;
        if (largo > 2 || salto.abs() == 1) && (1..=5).contains(&salto.abs()) {
            let comienzo = match clave[i] {
                'a' | 'A' | 'z' | 'Z' | '0' | '1' | '9' => 4.0,
                '2'..='8' => 10.0,
                _ => 26.0,
            };
            let baja = if salto < 0 { 2.0 } else { 1.0 };
            out.push(Hallazgo::nuevo(i, ultima + 1, comienzo * baja * largo as f64));
        }
        i = ultima;
    }
    out
}

impl Teclado {
    /// Teclas vecinas, una tras otra.
    fn recorridos(&self, clave: &[char], hallazgos: &mut Vec<Hallazgo>) {
        const CON_MAYUSCULAS: &str = "~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"ZXCVBNM<>?";
        let mut i = 0;
        while i + 1 < clave.len() {
            let mut altas = usize::from(!self.pad && CON_MAYUSCULAS.contains(clave[i]));
            let (mut j, mut vueltas, mut rumbo) = (i + 1, 0, None);
            while j < clave.len() {
                let vecinas = self.teclas.get(&clave[j - 1]).map_or(&[][..], Vec::as_slice);
                let en = |v: &Option<String>| v.as_ref()?.chars().position(|c| c == clave[j]);
                let Some((nuevo, cual)) = vecinas.iter().enumerate().find_map(|(n, v)| Some((n, en(v)?)))
                else {
                    break;
                };
                altas += usize::from(cual == 1);
                vueltas += usize::from(rumbo != Some(nuevo));
                rumbo = Some(nuevo);
                j += 1;
            }
            if j - i > 2 {
                hallazgos.push(Hallazgo::nuevo(i, j, self.cuesta(j - i, vueltas, altas)));
            }
            i = j;
        }
    }

    fn cuesta(&self, largo: usize, vueltas: usize, altas: usize) -> f64 {
        let teclas = self.teclas.len() as f64;
        let vecinas = self.teclas.values().flatten().flatten().count() as f64 / teclas;
        let mut intentos = 0.0;
        for i in 2..=largo {
            for j in 1..=vueltas.min(i - 1) {
                intentos += combinaciones(i - 1, j - 1) * teclas * vecinas.powi(j as i32);
            }
        }
        let bajas = largo - altas;
        let mayusculas = match (altas, bajas) {
            (0, _) => 1.0,
            (_, 0) => 2.0,
            _ => mezclas(altas, bajas),
        };
        (intentos * mayusculas).round()
    }
}

/// El signo que más se repite entre las palabras.
fn separadores(clave: &[char]) -> Vec<Hallazgo> {
    let veces = |s: char| clave.iter().filter(|c| **c == s).count();
    let separa = clave.iter().copied().filter(|c| " ,;:|/\\_.-".contains(*c));
    // Con empate gana el que sale primero.
    let Some(s) = separa.rev().max_by_key(|s| veces(*s)).filter(|s| veces(*s) > 1) else { return vec![] };
    let solo = |i: &usize| {
        let antes = clave[i - 1];
        clave[*i] == s && antes != s && antes != '\n' && clave.get(i + 1) != Some(&s)
    };
    (1..clave.len()).filter(solo).map(|i| Hallazgo::nuevo(i, i + 1, 10.0)).collect()
}

/// `unoDosTres`, `lunes-martes`: palabras de las listas con orden, una tras otra.
fn palabras_en_orden(clave: &[char], hallazgos: &mut Vec<Hallazgo>) {
    let mut palabras: Vec<_> = hallazgos.iter().filter_map(|h| Some((h.i, h.fin, h.orden?))).collect();
    palabras.sort_unstable();
    let mut hasta = 0;
    palabras.retain(|(i, fin, _)| {
        let sigue = *i >= hasta;
        if sigue {
            hasta = *fin;
        }
        sigue
    });

    for (n, (i, primera, _)) in palabras.iter().enumerate() {
        let (mut fin, mut huecos) = (*primera, vec![]);
        for (otra, termina, _) in &palabras[n + 1..] {
            let hueco = &clave[fin..*otra];
            let mayuscula = matches!(hueco, [c] if c.is_uppercase());
            if !mayuscula && !hueco.iter().all(|c| UNE.contains(c)) {
                break;
            }
            // Un hueco largo puede salir más caro que cortar aquí.
            if !huecos.is_empty() && hueco.len() > 1 {
                hallazgos.push(Hallazgo::nuevo(*i, fin, en_orden(&huecos)));
            }
            huecos.push(hueco);
            fin = *termina;
        }
        if !huecos.is_empty() {
            hallazgos.push(Hallazgo::nuevo(*i, fin, en_orden(&huecos)));
        }
    }
}

const UNE: [char; 4] = [' ', '-', '_', '.'];

/// De cuántas maneras se ordenan y se separan las palabras que dejan estos huecos.
fn en_orden(huecos: &[&[char]]) -> f64 {
    let opciones = |hueco: &[char]| if UNE.contains(&hueco[0]) { UNE.len() as f64 } else { 26.0 };
    let parejo = |hueco: &[char]| hueco.iter().all(|c| *c == hueco[0]);
    let maneras = |hueco: &[char]| {
        let largo = hueco.len();
        if parejo(hueco) { opciones(hueco) * largo as f64 } else { opciones(hueco).powi(largo as i32) }
    };
    let palabras = huecos.len() + 1;
    let orden = factorial(palabras) * 2f64.powi(palabras as i32 - 2);
    let llenos: Vec<&[char]> = huecos.iter().copied().filter(|h| !h.is_empty()).collect();
    let Some(primero) = llenos.first() else { return orden };
    let donde = if llenos.len() == huecos.len() { 1.0 } else { 2f64.powi(huecos.len() as i32) };
    let separar: f64 = if llenos.iter().all(|h| h == primero) {
        maneras(primero)
    } else if parejo(&llenos.concat()) {
        opciones(primero) * llenos.iter().map(|h| h.len() as f64).product::<f64>()
    } else {
        llenos.iter().map(|h| maneras(h)).product()
    };
    orden * donde * separar
}

/// Los intentos de la mejor manera de cubrir la contraseña: `n! · producto + 10000^(n - 1)`, donde `n` son
/// las partes. Lo que no es un hallazgo se adivina letra por letra.
fn menos_intentos(clave: &[char], hallazgos: Vec<Hallazgo>) -> f64 {
    let n = clave.len();
    let mut en: Vec<Vec<Hallazgo>> = (0..=n).map(|_| vec![]).collect();
    for h in hallazgos {
        en[h.fin].push(h);
    }
    // Por dónde termina y cuántas partes lleva: el producto, y si acaba letra por letra.
    let mut mejores: Vec<Vec<Option<(f64, bool)>>> = vec![vec![Some((1.0, false))]];
    let mut menos = 1.0;
    // Lo que multiplica y lo que se suma según cuántas partes sean.
    let pesos: Vec<(f64, f64)> = (0..=n + 1).map(|p| (factorial(p), 10_000f64.powi(p as i32 - 1))).collect();
    for fin in 1..=n {
        let mut aqui = vec![None; fin + 1];
        // Lo menos que se ha logrado con tantas partes o menos.
        let mut tope = vec![f64::INFINITY; fin + 1];
        let mut probar = |i: usize, intentos: f64, a_mano: bool| {
            for (partes, previo) in (1..).zip(&mejores[i]) {
                let Some((producto, antes_a_mano)) = previo else { continue };
                // Dos tramos letra por letra seguidos son uno solo.
                if a_mano && *antes_a_mano {
                    continue;
                }
                let producto = producto * intentos;
                let total = (pesos[partes].0 * producto + pesos[partes].1).min(f64::MAX);
                if tope[partes] <= total {
                    continue;
                }
                tope[partes..].iter_mut().take_while(|t| **t > total).for_each(|t| *t = total);
                aqui[partes] = Some((producto, a_mano));
            }
        };
        en[fin].sort_by_key(|h| h.i);
        for h in &en[fin] {
            let minimo = match h.fin - h.i {
                largo if largo == n => 1.0,
                1 => 10.0,
                _ => 50.0,
            };
            probar(h.i, h.intentos.max(minimo), false);
        }
        for i in 0..fin {
            let largo = fin - i;
            let intentos = if largo == 1 { 11.0 } else { 10f64.powi(largo as i32).min(f64::MAX) };
            probar(i, intentos, true);
        }
        menos = tope[fin];
        mejores.push(aqui);
    }
    menos
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buscar_letras_cambiadas_tiene_un_tope() {
        let clave: Vec<char> = "!1|!1|!1|!1|p4ssw0rd".chars().collect();
        let medidor = Medidor { conocidas: Indice::nuevo(std::iter::empty()), anio: 2026 };
        let halladas = |presupuesto| {
            let mut hallazgos = vec![];
            Cambiadas::buscar(&medidor, &clave, presupuesto, &mut hallazgos);
            hallazgos.len()
        };
        let todas = halladas(PRESUPUESTO);
        let con_menos: Vec<usize> = (0..12).map(|n| halladas(1 << n)).collect();
        assert!(con_menos.is_sorted(), "{con_menos:?}");
        assert!(con_menos[0] == 0 && con_menos.contains(&todas), "{con_menos:?} de {todas}");
        assert!(con_menos.iter().any(|n| (1..todas).contains(n)), "se queda con lo que alcanzó a encontrar");
    }
}
