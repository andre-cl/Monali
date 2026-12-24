//! Anticipos y pagos de cada cita, con las reglas de `backend/apps/scheduling/api.py`: no se editan ni se borran, se
//! anulan, y su número de recibo no vuelve a usarse. Todo en centavos.

use rusqlite::{OptionalExtension, Row, params};

use crate::base::{Boveda, ahora};
use crate::bitacora::Accion;
use crate::citas::{Cita, Estado};
use crate::pacientes::Paciente;
use crate::servicios::contexto;
use crate::{Error, Resultado, dinero, llaves};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Tipo {
    Anticipo,
    Pago,
}

impl Tipo {
    pub const TODOS: [Self; 2] = [Self::Anticipo, Self::Pago];

    /// Como se guarda, igual que en Monali.
    pub fn codigo(self) -> &'static str {
        ["anticipo", "pago"][self as usize]
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Metodo {
    Efectivo,
    Transferencia,
    Tarjeta,
    Otro,
}

impl Metodo {
    pub const TODOS: [Self; 4] = [Self::Efectivo, Self::Transferencia, Self::Tarjeta, Self::Otro];

    /// Como se guarda, igual que en Monali.
    pub fn codigo(self) -> &'static str {
        ["efectivo", "transferencia", "tarjeta", "otro"][self as usize]
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Pago {
    pub uid: String,
    /// El del recibo.
    pub numero: i64,
    pub cita: String,
    pub monto: i64,
    pub tipo: Tipo,
    pub metodo: Metodo,
    /// Segundos UTC.
    pub pagado: i64,
    /// Cuándo se anuló. Uno anulado se conserva, pero no cuenta.
    pub anulado: Option<i64>,
}

/// Lo que se debe de una cita.
#[derive(Clone, Debug, PartialEq)]
pub struct Cuenta {
    /// El que se congeló al completarla, o el que hoy tiene su tipo.
    pub precio: i64,
    pub pagado: i64,
    /// Por número, también los anulados.
    pub pagos: Vec<Pago>,
}

impl Cuenta {
    /// Negativo si se pagó de más.
    pub fn saldo(&self) -> i64 {
        self.precio - self.pagado
    }
}

/// Lo que dice un recibo.
#[derive(Clone, Debug, PartialEq)]
pub struct Recibo {
    pub pago: Pago,
    pub paciente: String,
    /// El nombre del tipo de cita.
    pub concepto: String,
    /// De la cita, en segundos UTC.
    pub inicio: i64,
}

const COLUMNAS: &str = "uid, numero, cita, monto, tipo, metodo, pagado, anulado FROM pago";

fn leer(f: &Row<'_>) -> rusqlite::Result<Pago> {
    let (tipo, metodo): (String, String) = (f.get(4)?, f.get(5)?);
    Ok(Pago {
        uid: f.get(0)?,
        numero: f.get(1)?,
        cita: f.get(2)?,
        monto: f.get(3)?,
        // La base no admite otros.
        tipo: Tipo::TODOS.into_iter().find(|t| t.codigo() == tipo).unwrap_or(Tipo::Pago),
        metodo: Metodo::TODOS.into_iter().find(|m| m.codigo() == metodo).unwrap_or(Metodo::Otro),
        pagado: f.get(6)?,
        anulado: f.get(7)?,
    })
}

impl Boveda {
    /// Precio, pagos y saldo de una cita. Queda en la bitácora.
    pub fn cuenta(&self, cita: &str) -> Resultado<Cuenta> {
        self.juntos(|| {
            let precio = self.precio(&self.cita(cita)?)?;
            let mut consulta =
                self.con.prepare(&format!("SELECT {COLUMNAS} WHERE cita = ? ORDER BY numero"))?;
            let pagos = consulta.query_map([cita], leer)?.collect::<Result<Vec<_>, _>>()?;
            let pagado = pagos.iter().filter(|p| p.anulado.is_none()).map(|p| p.monto).sum();
            self.registrar(Accion::PagoListar, cita, &[("pagos", pagos.len() as i64)])?;
            Ok(Cuenta { precio, pagado, pagos })
        })
    }

    fn precio(&self, cita: &Cita) -> Resultado<i64> {
        cita.precio.map_or_else(|| Ok(self.tipo(&cita.tipo)?.precio), Ok)
    }

    /// Registra lo que se cobró ahora por una cita, con el siguiente número de recibo, y devuelve su uid. Se admite más
    /// de lo que se debe; una cita cancelada ya no se cobra.
    pub fn cobrar(&self, cita: &str, monto: i64, tipo: Tipo, metodo: Metodo) -> Resultado<String> {
        self.cobrar_en(cita, monto, tipo, metodo, ahora() / 1000)
    }

    pub(crate) fn cobrar_en(
        &self,
        cita: &str,
        monto: i64,
        tipo: Tipo,
        metodo: Metodo,
        pagado: i64,
    ) -> Resultado<String> {
        if !(1..=dinero::MAXIMO).contains(&monto) {
            return Err(Error::Dato("monto"));
        }
        self.juntos(|| {
            if self.cita(cita)?.estado == Estado::Cancelada {
                return Err(Error::Dato("cancelada"));
            }
            // Cuentan también los anulados y los de pacientes bloqueados.
            let numero: i64 =
                self.con.query_row("SELECT ifnull(max(numero), 0) + 1 FROM pago", [], |f| f.get(0))?;
            let uid = llaves::uid();
            self.con.execute(
                "INSERT INTO pago VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                params![uid, numero, cita, monto, tipo.codigo(), metodo.codigo(), pagado],
            )?;
            let datos =
                [("numero", numero), ("tipo", tipo as i64), ("metodo", metodo as i64), ("monto", monto)];
            self.registrar(Accion::PagoAlta, &uid, &datos)?;
            Ok(uid)
        })
    }

    /// Deja de contar en el saldo. No se puede deshacer.
    pub fn anular_pago(&self, uid: &str) -> Resultado<()> {
        self.juntos(|| {
            let pago = self.pago(uid)?;
            if pago.anulado.is_some() {
                return Err(Error::Dato("anulado"));
            }
            self.uno("UPDATE pago SET anulado = ?2 WHERE uid = ?1", params![uid, ahora() / 1000])?;
            self.registrar(Accion::PagoAnular, uid, &[("numero", pago.numero)])
        })
    }

    /// Los datos de un recibo, también de uno anulado. Lleva el nombre del paciente: queda en la bitácora.
    pub fn recibo(&self, uid: &str) -> Resultado<Recibo> {
        self.juntos(|| {
            let pago = self.pago(uid)?;
            let cita = self.cita(&pago.cita)?;
            let sobre: Vec<u8> = self.con.query_row(
                "SELECT sobre FROM paciente_visible WHERE uid = ?",
                [&cita.paciente],
                |f| f.get(0),
            )?;
            let paciente: Paciente = self.abrir_json(&sobre, &contexto("paciente", &cita.paciente))?;
            self.registrar(Accion::PagoRecibo, uid, &[("numero", pago.numero)])?;
            let (paciente, concepto) = (paciente.nombre(), self.tipo(&cita.tipo)?.nombre);
            Ok(Recibo { pago, paciente, concepto, inicio: cita.inicio })
        })
    }

    /// Un pago, si su cita se puede ver.
    fn pago(&self, uid: &str) -> Resultado<Pago> {
        let consulta = format!("SELECT {COLUMNAS} WHERE uid = ?");
        let pago = self.con.query_row(&consulta, [uid], leer).optional()?.ok_or(Error::NoEsta)?;
        self.cita(&pago.cita)?;
        Ok(pago)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::base::Entrada;
    use crate::citas::Pedido;
    use crate::pruebas::{
        Agenda, CLAVE, abre, agenda, codigo, en_cada_paso, listo, lunes, matar_a_medias, mudo, nada_legible,
        paciente,
    };
    use crate::respaldo;

    const EFECTIVO: Metodo = Metodo::Efectivo;

    fn con_cita(dir: &std::path::Path) -> (Agenda, String) {
        let a = agenda(dir);
        let cita = a.b.agendar(&a.pedido(lunes(0, 10, 0))).unwrap();
        (a, cita)
    }

    fn numeros(b: &Boveda, cita: &str) -> Vec<(i64, bool)> {
        b.cuenta(cita).unwrap().pagos.iter().map(|p| (p.numero, p.anulado.is_some())).collect()
    }

    // De aquí hasta el siguiente aviso, los casos de `backend/tests/scheduling/test_pagos.py`.

    #[test]
    fn un_anticipo_se_registra_y_baja_el_saldo() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        assert_eq!(a.b.cuenta(&cita).unwrap(), Cuenta { precio: 80_000, pagado: 0, pagos: vec![] });
        let uid = a.b.cobrar(&cita, 30_000, Tipo::Anticipo, Metodo::Transferencia).unwrap();
        let cuenta = a.b.cuenta(&cita).unwrap();
        assert_eq!((cuenta.precio, cuenta.pagado, cuenta.saldo()), (80_000, 30_000, 50_000));
        let [pago] = &cuenta.pagos[..] else { panic!() };
        assert_eq!((&pago.uid, pago.numero, pago.monto, pago.anulado), (&uid, 1, 30_000, None));
        assert_eq!((pago.tipo, pago.metodo), (Tipo::Anticipo, Metodo::Transferencia));
        assert!((ahora() / 1000 - pago.pagado).abs() < 60);
    }

    #[test]
    fn el_monto_es_positivo_y_cabe_en_monali() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        for monto in [0, -500, dinero::MAXIMO + 1] {
            assert_eq!(codigo(a.b.cobrar(&cita, monto, Tipo::Pago, EFECTIVO)), "monto");
        }
        assert!(numeros(&a.b, &cita).is_empty());
        a.b.cobrar(&cita, dinero::MAXIMO, Tipo::Pago, EFECTIVO).unwrap();
        assert_eq!(a.b.cuenta(&cita).unwrap().saldo(), 80_000 - dinero::MAXIMO, "se puede pagar de más");
    }

    #[test]
    fn anular_conserva_el_recibo_y_regresa_el_saldo_una_sola_vez() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        let uid = a.b.cobrar(&cita, 80_000, Tipo::Pago, EFECTIVO).unwrap();
        assert_eq!(a.b.cuenta(&cita).unwrap().saldo(), 0);
        a.b.anular_pago(&uid).unwrap();
        assert_eq!(codigo(a.b.anular_pago(&uid)), "anulado");
        let cuenta = a.b.cuenta(&cita).unwrap();
        assert_eq!((cuenta.pagado, cuenta.saldo(), cuenta.pagos.len()), (0, 80_000, 1));
        assert!(cuenta.pagos[0].anulado.is_some());
        assert!(a.b.recibo(&uid).unwrap().pago.anulado.is_some(), "su recibo todavía sale");
    }

    #[test]
    fn una_cancelada_no_se_cobra_y_conserva_lo_que_ya_tenia() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        a.b.cobrar(&cita, 30_000, Tipo::Anticipo, EFECTIVO).unwrap();
        a.b.marcar(&cita, Estado::Cancelada).unwrap();
        assert_eq!(codigo(a.b.cobrar(&cita, 1, Tipo::Pago, EFECTIVO)), "cancelada");
        assert_eq!(a.b.cuenta(&cita).unwrap().pagado, 30_000);
        // Las demás sí se cobran, también si no se presentó.
        for (hora, estado) in (9..).step_by(2).zip(Estado::TODOS) {
            let cita = a.b.agendar(&Pedido { estado, ..a.pedido(lunes(1, hora, 0)) }).unwrap();
            let cobrada = codigo(a.b.cobrar(&cita, 1, Tipo::Pago, EFECTIVO));
            assert_eq!(cobrada, if estado == Estado::Cancelada { "cancelada" } else { "" });
        }
    }

    #[test]
    fn el_recibo_trae_los_datos_de_su_cita_y_queda_en_la_bitacora() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        let uid = a.b.cobrar(&cita, 30_000, Tipo::Anticipo, EFECTIVO).unwrap();
        let recibo = a.b.recibo(&uid).unwrap();
        assert_eq!(recibo.paciente, paciente().nombre());
        assert_eq!((&*recibo.concepto, recibo.inicio), ("Sesión", a.b.cita(&cita).unwrap().inicio));
        let eventos = a.b.eventos(&Default::default(), 1).unwrap();
        assert_eq!((&*eventos[0].accion, &*eventos[0].objeto), ("pago.recibo", &*uid));
        assert_eq!(codigo(a.b.recibo("x")), "no_esta");
        assert_eq!(codigo(a.b.cobrar("x", 1, Tipo::Pago, EFECTIVO)), "no_esta");
    }

    // Hasta aquí los de Monali.

    #[test]
    fn el_precio_es_el_de_hoy_hasta_que_se_completa() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        a.cambiar_tipo(|t| t.precio = 95_050);
        assert_eq!(a.b.cuenta(&cita).unwrap().precio, 95_050);
        a.b.marcar(&cita, Estado::Completada).unwrap();
        a.cambiar_tipo(|t| t.precio = 1);
        assert_eq!(a.b.cuenta(&cita).unwrap().precio, 95_050);
    }

    /// Ni al anular, ni al cerrar y volver a abrir, ni al restaurar un respaldo.
    #[test]
    fn un_numero_de_recibo_no_se_repite() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        let cobrar = |b: &Boveda| b.cobrar(&cita, 100, Tipo::Pago, EFECTIVO).unwrap();
        cobrar(&a.b);
        a.b.anular_pago(&cobrar(&a.b)).unwrap();
        cobrar(&a.b);
        a.b.anular_pago(&cobrar(&a.b)).unwrap();
        // Uno que falla no gasta su número.
        let falla: Resultado<()> = a.b.juntos(|| {
            cobrar(&a.b);
            Err(Error::NoCoincide)
        });
        assert_eq!(codigo(falla), "no_coincide");
        drop(a);
        let b = abre(dir.path(), CLAVE).unwrap();
        let ultimo = cobrar(&b);
        b.anular_pago(&ultimo).unwrap();
        let antes = numeros(&b, &cita);
        assert_eq!(antes, [(1, false), (2, true), (3, false), (4, true), (5, true)]);
        let (usb, otra) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        let copia = respaldo::crear(&b, usb.path(), 3).unwrap();
        let datos = otra.path().join("datos");
        let b = respaldo::restaurar(&copia, &datos, Entrada::Clave(CLAVE), &mudo()).unwrap();
        assert_eq!(numeros(&b, &cita), antes);
        cobrar(&b);
        assert_eq!(numeros(&b, &cita).last(), Some(&(6, false)));
    }

    #[test]
    fn un_pago_solo_se_anula_y_una_vez_ni_con_sql_directo() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        let otra = a.b.agendar(&a.pedido(lunes(0, 12, 0))).unwrap();
        let cobrar = || a.b.cobrar(&cita, 100, Tipo::Pago, EFECTIVO).unwrap();
        let (uno, anulado, ultimo) = (cobrar(), cobrar(), cobrar());
        a.b.anular_pago(&anulado).unwrap();
        let antes = a.b.cuenta(&cita).unwrap();
        for relaciones in ["ON", "OFF"] {
            a.b.con.execute_batch(&format!("PRAGMA foreign_keys={relaciones}")).unwrap();
            for cambio in [
                "uid = 'x'",
                &format!("uid = '{ultimo}'"),
                "numero = 9",
                "numero = 3",
                &format!("cita = '{otra}'"),
                "monto = 1",
                "tipo = 'anticipo'",
                "metodo = 'tarjeta'",
                "pagado = pagado + 1",
                "anulado = NULL",
                // Ni aprovechando que se anula.
                "monto = 1, anulado = 5",
                "numero = 9, anulado = 5",
                "uid = 'x', anulado = 5",
            ] {
                for o in ["", "OR REPLACE", "OR IGNORE"] {
                    for uid in [&uno, &anulado] {
                        a.negado(&format!("UPDATE {o} pago SET {cambio} WHERE uid = '{uid}'"));
                    }
                }
            }
            a.negado(&format!("UPDATE pago SET anulado = anulado + 1 WHERE uid = '{anulado}'"));
            for sql in [
                "DELETE FROM pago".to_owned(),
                format!("DELETE FROM pago WHERE uid = '{ultimo}'"),
                format!("DELETE FROM pago WHERE uid = '{anulado}'"),
                // Por el uid, por el número, o con uno que ya se saltó.
                format!(
                    "REPLACE INTO pago SELECT uid, 9, cita, 1, tipo, metodo, pagado, NULL FROM pago WHERE uid = '{uno}'"
                ),
                format!("REPLACE INTO pago VALUES ('x', 2, '{cita}', 1, 'pago', 'otro', 5, NULL)"),
                format!("INSERT INTO pago VALUES ('x', 3, '{cita}', 1, 'pago', 'otro', 5, NULL)"),
                format!("INSERT OR IGNORE INTO pago VALUES ('x', 1, '{cita}', 1, 'pago', 'otro', 5, NULL)"),
                format!(
                    "INSERT INTO pago SELECT * FROM pago WHERE uid = '{uno}' ON CONFLICT DO UPDATE SET monto = 1"
                ),
            ] {
                a.negado(&sql);
            }
            assert_eq!(a.b.cuenta(&cita).unwrap(), antes);
        }
        assert!(a.b.con.prepare("SELECT rowid FROM pago").is_err(), "sin otra forma de reemplazar una fila");
        for (numero, monto, tipo) in [(0, 1, "pago"), (9, 0, "pago"), (9, -1, "pago"), (9, 1, "otro")] {
            let sql = format!(
                "INSERT INTO pago VALUES ('x', {numero}, '{cita}', {monto}, '{tipo}', 'otro', 5, NULL)"
            );
            assert!(a.b.con.execute(&sql, []).is_err(), "{sql}");
        }
        a.b.anular_pago(&uno).unwrap();
    }

    /// El proceso de la prueba que sigue: un pago guardado y otro al que lo matan antes de terminar.
    #[test]
    fn hijo_que_cobra_y_espera() {
        let Some(dir) = std::env::var_os("MONALI_PRUEBA_HIJO") else { return };
        let b = abre(dir.as_ref(), CLAVE).unwrap();
        let cita = b.citas(0, i64::MAX).unwrap().remove(0).uid;
        b.cobrar(&cita, 100, Tipo::Pago, EFECTIVO).unwrap();
        let _ = b.juntos(|| -> Resultado<()> {
            b.cobrar(&cita, 200, Tipo::Pago, EFECTIVO)?;
            listo(dir.as_ref())
        });
    }

    #[test]
    fn matar_el_programa_deja_el_pago_completo_o_no_lo_deja() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        drop(a);
        matar_a_medias("pagos::tests::hijo_que_cobra_y_espera", dir.path());
        nada_legible(dir.path());
        let b = abre(dir.path(), CLAVE).unwrap();
        assert_eq!(numeros(&b, &cita), [(1, false)]);
        assert_eq!(b.cuenta(&cita).unwrap().pagado, 100);
        assert!(matches!(b.verificar_bitacora().unwrap(), crate::bitacora::Estado::Integra(_)));
        b.cobrar(&cita, 300, Tipo::Pago, EFECTIVO).unwrap();
        assert_eq!(numeros(&b, &cita), [(1, false), (2, false)]);
    }

    /// Lo que se ve si el disco falla justo después de guardar: el pago está, con su número, y no se cobra dos veces.
    #[test]
    fn si_falla_al_terminar_el_pago_ya_esta() {
        let dir = tempfile::tempdir().unwrap();
        let (a, cita) = con_cita(dir.path());
        let falla = |_| Err(Error::Archivo(std::io::ErrorKind::StorageFull.into()));
        assert_eq!(codigo(en_cada_paso(falla, || a.b.cobrar(&cita, 100, Tipo::Pago, EFECTIVO))), "archivo");
        assert_eq!(numeros(&a.b, &cita), [(1, false)]);
    }
}
