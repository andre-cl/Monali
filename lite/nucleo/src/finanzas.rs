//! Gastos del consultorio, y lo que entra y sale en un periodo, como `backend/apps/finance`. Todo en centavos.

use jiff::ToSpan;
use jiff::civil::Date;
use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};

use crate::agenda::{instante, razonable};
use crate::base::Boveda;
use crate::bitacora::Accion;
use crate::servicios::contexto;
use crate::{Error, Resultado, dinero, llaves};

/// Con los nombres de Monali.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Categoria {
    #[default]
    Renta,
    Servicios,
    Nomina,
    Material,
    Honorarios,
    Impuestos,
    Otro,
}

impl Categoria {
    pub const TODAS: [Self; 7] = [
        Self::Renta,
        Self::Servicios,
        Self::Nomina,
        Self::Material,
        Self::Honorarios,
        Self::Impuestos,
        Self::Otro,
    ];
}

/// Lo que se serializa es lo que va en el sobre.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Gasto {
    /// Vacío: es nuevo.
    #[serde(skip)]
    pub uid: String,
    pub concepto: String,
    pub categoria: Categoria,
    #[serde(skip)]
    pub monto: i64,
    /// Si es mensual, la primera vez.
    #[serde(skip)]
    pub fecha: Date,
    #[serde(skip)]
    pub mensual: bool,
    /// El último día en que todavía se repite. `None`: sin término.
    #[serde(skip)]
    pub hasta: Option<Date>,
}

impl Gasto {
    fn limpio(&self) -> Resultado<Self> {
        let hasta = self.hasta.filter(|_| self.mensual);
        let g = Self { concepto: self.concepto.trim().into(), hasta, ..self.clone() };
        razonable(g.fecha.into())?;
        hasta.map_or(Ok(()), |h| razonable(h.into()))?;
        let bien = [
            ((1..=200).contains(&g.concepto.chars().count()), "concepto"),
            ((1..=dinero::MAXIMO).contains(&g.monto), "monto"),
            (hasta.is_none_or(|h| h >= g.fecha), "hasta"),
        ];
        bien.into_iter().find(|(bien, _)| !bien).map_or(Ok(g), |(_, codigo)| Err(Error::Dato(codigo)))
    }

    /// Cuántas veces cae en `[desde, hasta)`. Uno mensual cae el mismo día de cada mes, o el último si ese mes no lo
    /// tiene.
    fn veces(&self, desde: Date, hasta: Date) -> i64 {
        let cae = |mes: Date| mes.with().day(self.fecha.day().min(mes.days_in_month())).build().ok();
        let meses = self.fecha.first_of_month().series(1.month()).map_while(cae);
        meses
            .take(if self.mensual { usize::MAX } else { 1 })
            .take_while(|dia| *dia < hasta && self.hasta.is_none_or(|h| *dia <= h))
            .filter(|dia| *dia >= desde)
            .count() as i64
    }
}

/// Lo de un periodo.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Resumen {
    /// Los pagos que se hicieron en el periodo, de la cita que sean, sin los anulados.
    pub cobrado: i64,
    /// Lo que falta de pagar de las citas que se atendieron en el periodo.
    pub pendiente: i64,
    pub gastos: i64,
}

impl Resumen {
    /// Lo que entró menos lo que salió. Lo pendiente no cuenta.
    pub fn utilidad(&self) -> i64 {
        self.cobrado - self.gastos
    }
}

fn revisar(desde: Date, hasta: Date) -> Resultado<()> {
    razonable(desde.into())?;
    razonable(hasta.into())?;
    if desde < hasta { Ok(()) } else { Err(Error::Dato("rango")) }
}

impl Boveda {
    /// Los que caen en `[desde, hasta)` y los mensuales que siguen vigentes, por fecha. Queda en la bitácora.
    pub fn gastos(&self, desde: Date, hasta: Date) -> Resultado<Vec<Gasto>> {
        self.juntos(|| {
            let gastos = self.leer_gastos(desde, hasta)?;
            self.registrar(Accion::GastoListar, "", &[("gastos", gastos.len() as i64)])?;
            Ok(gastos)
        })
    }

    fn leer_gastos(&self, desde: Date, hasta: Date) -> Resultado<Vec<Gasto>> {
        revisar(desde, hasta)?;
        // Las fechas son AAAA-MM-DD: como texto quedan en orden.
        let mut consulta = self.con.prepare(
                "SELECT uid, sobre, monto, fecha, mensual, hasta FROM gasto
                 WHERE fecha < ?2 AND iif(mensual, hasta IS NULL OR hasta >= ?1, fecha >= ?1) ORDER BY fecha, uid",
            )?;
        let mut filas = consulta.query([desde.to_string(), hasta.to_string()])?;
        let mut gastos = vec![];
        while let Some(f) = filas.next()? {
            let (uid, fecha, hasta): (String, String, Option<String>) = (f.get(0)?, f.get(3)?, f.get(5)?);
            let dia = |texto: String| texto.parse::<Date>().map_err(|_| Error::Dato("fecha"));
            let sobre: Gasto = self.abrir_json(&f.get::<_, Vec<u8>>(1)?, &contexto("gasto", &uid))?;
            gastos.push(Gasto {
                uid,
                monto: f.get(2)?,
                fecha: dia(fecha)?,
                mensual: f.get(4)?,
                hasta: hasta.map(dia).transpose()?,
                ..sobre
            });
        }
        Ok(gastos)
    }

    /// Lo crea o lo cambia, y devuelve su uid.
    pub fn guardar_gasto(&self, gasto: &Gasto) -> Resultado<String> {
        let g = gasto.limpio()?;
        self.juntos(|| {
            let (uid, accion, sql) = if g.uid.is_empty() {
                (llaves::uid(), Accion::GastoAlta, "INSERT INTO gasto VALUES (?1, ?2, ?3, ?4, ?5, ?6)")
            } else {
                let sql = "UPDATE gasto SET fecha = ?2, monto = ?3, mensual = ?4, hasta = ?5, sobre = ?6 WHERE uid = ?1";
                (g.uid.clone(), Accion::GastoEditar, sql)
            };
            let sobre = self.cifrar_json(&g, &contexto("gasto", &uid))?;
            let (fecha, hasta) = (g.fecha.to_string(), g.hasta.map(|h| h.to_string()));
            self.uno(sql, params![uid, fecha, g.monto, g.mensual, hasta, sobre])?;
            self.registrar(accion, &uid, &[("monto", g.monto), ("mensual", g.mensual.into())])?;
            Ok(uid)
        })
    }

    /// Como en Monali, un gasto sí se borra: la bitácora conserva cuánto era.
    pub fn borrar_gasto(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            let consulta = "SELECT monto, mensual FROM gasto WHERE uid = ?";
            let fila: Option<(i64, i64)> =
                self.con.query_row(consulta, [uid], |f| Ok((f.get(0)?, f.get(1)?))).optional()?;
            let (monto, mensual) = fila.ok_or(Error::NoEsta)?;
            self.uno("DELETE FROM gasto WHERE uid = ?", [uid])?;
            self.registrar(Accion::GastoBorrar, uid, &[("monto", monto), ("mensual", mensual)])
        })
    }

    /// Lo que entró y salió en `[desde, hasta)`, de medianoche a medianoche en la zona del perfil. Las citas de
    /// pacientes bloqueados no cuentan, tampoco lo que pagaron, como en Monali.
    pub fn finanzas(&self, desde: Date, hasta: Date) -> Resultado<Resumen> {
        self.juntos(|| {
            let gastos =
                self.leer_gastos(desde, hasta)?.iter().map(|g| g.monto * g.veces(desde, hasta)).sum();
            let zona = self.perfil()?.zona();
            let bordes = [desde, hasta].map(|dia| instante(dia, 0, 0, &zona));
            let suma = |sql| self.con.query_row(sql, bordes, |f| f.get::<_, i64>(0));
            let cobrado = suma(
                "SELECT ifnull(sum(g.monto), 0) FROM pago g JOIN cita c ON c.uid = g.cita
                 JOIN paciente_visible p ON p.uid = c.paciente
                 WHERE g.anulado IS NULL AND g.pagado >= ? AND g.pagado < ?",
            )?;
            // Lo que alguien pagó de más no baja lo que deben otras citas.
            let pendiente = suma(
                "SELECT ifnull(sum(max(0, c.precio -
                   (SELECT ifnull(sum(monto), 0) FROM pago WHERE cita = c.uid AND anulado IS NULL))), 0)
                 FROM cita c JOIN paciente_visible p ON p.uid = c.paciente
                 WHERE c.estado = 'completada' AND c.inicio >= ? AND c.inicio < ?",
            )?;
            self.registrar(Accion::Finanzas, "", &[("desde", bordes[0]), ("hasta", bordes[1])])?;
            Ok(Resumen { cobrado, pendiente, gastos })
        })
    }
}

#[cfg(test)]
mod tests {
    use jiff::civil::{DateTime, date};
    use jiff::tz::TimeZone;
    use serde_json::Value;

    use super::*;
    use crate::agenda::aproximado;
    use crate::citas::{Estado, Pedido};
    use crate::dinero::monto;
    use crate::pacientes::Paciente;
    use crate::pagos::{Metodo, Tipo};
    use crate::perfil::Perfil;
    use crate::pruebas::{agenda, codigo, contiene, crear, lista, lunes, paciente, texto};
    use crate::servicios::{self, Modalidad};

    fn gasto(concepto: &str, monto: i64, fecha: Date) -> Gasto {
        Gasto { concepto: concepto.into(), monto, fecha, ..Gasto::default() }
    }

    fn mensual(fecha: Date, hasta: Option<Date>) -> Gasto {
        Gasto { mensual: true, hasta, ..gasto("Internet", 100, fecha) }
    }

    // Los casos de `backend/tests/finance/test_gastos.py` y `test_resumen.py`.

    #[test]
    fn se_repite_cada_mes_hasta_su_fecha_final() {
        for (fecha, hasta, desde, antes, veces) in [
            (date(2026, 1, 31), None, date(2026, 2, 1), date(2026, 4, 1), 2), // 28 de feb y 31 de mar
            (date(2026, 1, 31), Some(date(2026, 3, 15)), date(2026, 2, 1), date(2026, 5, 1), 1),
            (date(2026, 3, 10), None, date(2026, 2, 1), date(2026, 5, 1), 2), // empieza dentro del rango
            (date(2026, 3, 10), Some(date(2026, 3, 10)), date(2026, 3, 10), date(2026, 3, 11), 1), // incluido
            (date(2025, 12, 1), None, date(2026, 1, 2), date(2026, 2, 1), 0),
            // Los que siguen son de Lite: bisiesto, y el 31 que cae el 30 y vuelve al 31.
            (date(2028, 1, 31), None, date(2028, 2, 29), date(2028, 3, 1), 1),
            (date(2026, 3, 31), None, date(2026, 4, 30), date(2026, 5, 31), 1),
        ] {
            assert_eq!(mensual(fecha, hasta).veces(desde, antes), veces, "{fecha} {desde}");
        }
        let unico = gasto("x", 1, date(2026, 3, 31));
        assert_eq!(unico.veces(date(2026, 3, 1), date(2026, 6, 1)), 1);
        assert_eq!(unico.veces(date(2026, 4, 1), date(2026, 6, 1)), 0);
    }

    #[test]
    fn un_gasto_se_crea_se_lista_se_cambia_y_se_borra() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let (desde, hasta) = (date(2026, 11, 1), date(2026, 12, 1));
        let uid = b.guardar_gasto(&gasto(" Renta de noviembre ", 650_000, date(2026, 11, 5))).unwrap();
        let [guardado] = &b.gastos(desde, hasta).unwrap()[..] else { panic!() };
        let esperado = Gasto { uid: uid.clone(), ..gasto("Renta de noviembre", 650_000, date(2026, 11, 5)) };
        assert_eq!(*guardado, esperado);
        let cambio = Gasto {
            monto: 700_000,
            categoria: Categoria::Impuestos,
            mensual: true,
            hasta: Some(date(2027, 1, 5)),
            ..esperado
        };
        assert_eq!(b.guardar_gasto(&cambio).unwrap(), uid);
        assert_eq!(b.gastos(desde, hasta).unwrap(), [cambio]);
        b.borrar_gasto(&uid).unwrap();
        assert!(b.gastos(desde, hasta).unwrap().is_empty());
        assert_eq!(codigo(b.borrar_gasto(&uid)), "no_esta");
        let fantasma = Gasto { uid, ..gasto("x", 1, desde) };
        assert_eq!(codigo(b.guardar_gasto(&fantasma)), "no_esta");
        let eventos = b.eventos(&Default::default(), 100).unwrap();
        let acciones: Vec<_> =
            eventos.iter().rev().map(|e| &*e.accion).filter(|a| a.starts_with("gasto.")).collect();
        let listar = "gasto.listar";
        assert_eq!(acciones, ["gasto.alta", listar, "gasto.editar", listar, "gasto.borrar", listar]);
        assert!(!contiene(format!("{eventos:?}").as_bytes(), b"Renta"));
    }

    #[test]
    fn el_periodo_trae_los_mensuales_vigentes() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let enero = date(2026, 1, 10);
        b.guardar_gasto(&mensual(enero, None)).unwrap();
        b.guardar_gasto(&Gasto { concepto: "Luz vieja".into(), ..mensual(enero, Some(date(2026, 6, 30))) })
            .unwrap();
        b.guardar_gasto(&gasto("Octubre", 100, date(2026, 10, 10))).unwrap();
        let conceptos = |desde, hasta| -> Vec<String> {
            b.gastos(desde, hasta).unwrap().into_iter().map(|g| g.concepto).collect()
        };
        assert_eq!(conceptos(date(2026, 11, 1), date(2026, 12, 1)), ["Internet"]);
        assert_eq!(conceptos(date(2026, 6, 30), date(2026, 10, 11)).len(), 3);
        assert_eq!(conceptos(date(2026, 7, 1), date(2026, 10, 10)), ["Internet"]);
        assert!(conceptos(date(2025, 1, 1), enero).is_empty());
    }

    #[test]
    fn lo_que_no_es_un_gasto_o_un_periodo_dice_que_esta_mal() {
        let dir = tempfile::tempdir().unwrap();
        let b = crear(dir.path()).unwrap();
        let dia = date(2026, 11, 5);
        for (malo, esperado) in [
            (gasto("  ", 1, dia), "concepto"),
            (gasto(&"é".repeat(201), 1, dia), "concepto"),
            (gasto("x", 0, dia), "monto"),
            (gasto("x", -500, dia), "monto"),
            (gasto("x", dinero::MAXIMO + 1, dia), "monto"),
            (gasto("x", 1, date(26, 11, 5)), "fecha"),
            (mensual(dia, Some(date(2026, 11, 4))), "hasta"),
            (mensual(dia, Some(date(2926, 11, 4))), "fecha"),
        ] {
            assert_eq!(codigo(b.guardar_gasto(&malo)), esperado, "{malo:?}");
        }
        b.guardar_gasto(&gasto(&"é".repeat(200), dinero::MAXIMO, dia)).unwrap();
        for (desde, hasta, esperado) in
            [(dia, dia, "rango"), (dia, date(2026, 11, 1), "rango"), (date(26, 1, 1), dia, "fecha")]
        {
            assert_eq!(codigo(b.finanzas(desde, hasta)), esperado);
            assert_eq!(codigo(b.gastos(desde, hasta)), esperado);
        }
    }

    /// Las cuentas que dio el código de Monali con los mismos datos: `backend/tests/finance/test_lite.py`. Se vuelven a
    /// generar con `make lite-muestras`.
    #[test]
    fn las_cuentas_son_las_de_monali_al_centavo() {
        let muestra: Value = serde_json::from_str(include_str!("../tests/muestras/finanzas.json")).unwrap();
        let centavos = |v: &Value| match texto(v).strip_prefix('-') {
            Some(resto) => -dinero::centavos(resto).unwrap(),
            None => dinero::centavos(texto(v)).unwrap(),
        };
        let dia = |v: &Value| texto(v).parse::<Date>().unwrap();
        let entrada = &muestra["entrada"];
        for (nombre, salida) in muestra["zonas"].as_object().unwrap() {
            let dir = tempfile::tempdir().unwrap();
            let a = agenda(dir.path());
            let b = &a.b;
            b.guardar_perfil(&Perfil { zona: nombre.clone(), ..b.perfil().unwrap() }).unwrap();
            let zona = TimeZone::get(nombre).unwrap();
            let pacientes: Vec<_> = lista(&entrada["pacientes"])
                .iter()
                .map(|p| {
                    let apellidos = "Prueba López".into();
                    let p = Paciente { nombres: texto(&p["nombre"]).into(), apellidos, ..paciente() };
                    b.guardar_paciente(&p).unwrap().uid
                })
                .collect();
            let mut tipos = vec![];
            for t in lista(&entrada["tipos"]) {
                let en_linea = t["en_linea"].as_bool().unwrap();
                let mut tipo = servicios::Tipo {
                    uid: String::new(),
                    nombre: texto(&t["nombre"]).into(),
                    duracion: 50,
                    precio: centavos(&t["precio"]),
                    color: "#3366AA".into(),
                    modalidad: if en_linea { Modalidad::EnLinea } else { Modalidad::Presencial },
                    prueba: String::new(),
                    activo: true,
                };
                tipo.uid = b.guardar_tipo(&tipo).unwrap();
                tipos.push(tipo);
            }
            let mut recibos = lista(&salida["recibos"]).iter();
            let mut citas = vec![];
            for c in lista(&entrada["citas"]) {
                let tipo = &tipos[c["tipo"].as_u64().unwrap() as usize];
                let pedido = Pedido {
                    paciente: &pacientes[c["paciente"].as_u64().unwrap() as usize],
                    tipo: &tipo.uid,
                    sala: (tipo.modalidad == Modalidad::Presencial).then_some(&*a.salas[0]),
                    inicio: texto(&c["inicio"]).parse().unwrap(),
                    estado: Estado::Confirmada,
                };
                let cita = b.agendar(&pedido).unwrap();
                for p in c["pagos"].as_array().unwrap() {
                    let tipo = Tipo::TODOS.into_iter().find(|t| t.codigo() == texto(&p["tipo"])).unwrap();
                    let metodo =
                        Metodo::TODOS.into_iter().find(|m| m.codigo() == texto(&p["metodo"])).unwrap();
                    let pagado = aproximado(texto(&p["pagado"]).parse::<DateTime>().unwrap(), &zona);
                    let uid = b.cobrar_en(&cita, centavos(&p["monto"]), tipo, metodo, pagado).unwrap();
                    if p["anulado"].as_bool().unwrap() {
                        b.anular_pago(&uid).unwrap();
                    }
                    // Lo que dice cada recibo también es lo de Monali.
                    let (r, suyo) = (b.recibo(&uid).unwrap(), recibos.next().unwrap());
                    let segundos = |v: &Value| texto(v).parse::<jiff::Timestamp>().unwrap().as_second();
                    assert_eq!(r.pago.numero, suyo["numero"].as_i64().unwrap());
                    assert_eq!(r.pago.monto, centavos(&suyo["monto"]));
                    assert_eq!((r.pago.tipo.codigo(), r.pago.metodo.codigo()), {
                        (texto(&suyo["tipo"]), texto(&suyo["metodo"]))
                    });
                    assert_eq!(r.pago.anulado.is_some(), suyo["anulado"].as_bool().unwrap());
                    assert_eq!(
                        (&*r.paciente, &*r.concepto),
                        (texto(&suyo["paciente"]), texto(&suyo["concepto"]))
                    );
                    assert_eq!(
                        (r.pago.pagado, r.inicio),
                        (segundos(&suyo["fecha"]), segundos(&suyo["cita"]))
                    );
                }
                let estado = Estado::TODOS.into_iter().find(|e| e.codigo() == texto(&c["estado"])).unwrap();
                b.marcar(&cita, estado).unwrap();
                citas.push(cita);
            }
            assert!(recibos.next().is_none());
            for (tipo, t) in tipos.into_iter().zip(lista(&entrada["tipos"])) {
                b.guardar_tipo(&servicios::Tipo { precio: centavos(&t["despues"]), ..tipo }).unwrap();
            }
            for g in lista(&entrada["gastos"]) {
                b.guardar_gasto(&Gasto {
                    mensual: g["mensual"].as_bool().unwrap(),
                    hasta: g["hasta"].as_str().map(|h| h.parse().unwrap()),
                    ..gasto("Gasto sintético", centavos(&g["monto"]), dia(&g["fecha"]))
                })
                .unwrap();
            }
            for (uid, p) in pacientes.iter().zip(lista(&entrada["pacientes"])) {
                if p["bloqueado"].as_bool().unwrap() {
                    b.bloquear_paciente(uid, "").unwrap();
                }
            }

            for (cita, suya) in citas.iter().zip(lista(&salida["cuentas"])) {
                if suya.is_null() {
                    assert_eq!(codigo(b.cuenta(cita)), "no_esta");
                    continue;
                }
                let c = b.cuenta(cita).unwrap();
                let suya = ["precio", "pagado", "saldo"].map(|k| centavos(&suya[k]));
                assert_eq!([c.precio, c.pagado, c.saldo()], suya, "{nombre}");
            }
            for rango in lista(&salida["rangos"]) {
                let r = b.finanzas(dia(&rango["desde"]), dia(&rango["hasta"])).unwrap();
                let suyo = ["cobrado", "pendiente", "gastos", "utilidad"].map(|k| centavos(&rango[k]));
                assert_eq!([r.cobrado, r.pendiente, r.gastos, r.utilidad()], suyo, "{nombre} {rango}");
            }
        }
    }

    /// Las citas del prototipo quedaron con un tipo sin precio: aunque se completen, no deben nada.
    #[test]
    fn una_cita_sin_precio_no_queda_pendiente() {
        let dir = tempfile::tempdir().unwrap();
        let a = agenda(dir.path());
        a.cambiar_tipo(|t| t.precio = 0);
        let cita = a.b.agendar(&Pedido { estado: Estado::Completada, ..a.pedido(lunes(0, 10, 0)) }).unwrap();
        let resumen = || a.b.finanzas(date(2026, 11, 1), date(2026, 12, 1)).unwrap();
        assert_eq!((resumen(), a.b.cuenta(&cita).unwrap().saldo()), (Resumen::default(), 0));
        a.b.cobrar_en(&cita, 5, Tipo::Pago, Metodo::Otro, a.b.cita(&cita).unwrap().inicio).unwrap();
        assert_eq!((resumen().pendiente, resumen().cobrado), (0, 5));
        assert_eq!(monto(a.b.cuenta(&cita).unwrap().saldo()), "-0.05");
    }
}
