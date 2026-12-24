//! Los pagos de una cita y sus recibos, los gastos y las finanzas de un periodo.

use std::rc::Rc;

use jiff::ToSpan;
use jiff::civil::Date;
use jiff::tz::TimeZone;
use monali_nucleo::agenda::{hoy, local, lugar};
use monali_nucleo::finanzas::{Categoria, Gasto};
use monali_nucleo::pagos::{Metodo, Recibo, Tipo};
use monali_nucleo::perfil::Perfil;
use monali_nucleo::{Error, Resultado, dinero, pdf};
use serde_json::{Value, json};
use slint::{Model, ModelRc, SharedString};

use crate::citas::{escribir_fecha, leer_fecha, poner_vista};
use crate::expedientes::Salida;
use crate::{
    Acciones, App, Confirmar, CuentaAbierta, Datos, Fila, FormaGasto, FormaPago, Pantalla, ResumenVisto,
    Sesion, Textos, VistaAgenda, modelo,
};

/// «$1,200.50», o «-$5.00» si se pagó de más.
pub fn pesos(centavos: i64) -> SharedString {
    let signo = if centavos < 0 { "-" } else { "" };
    format!("{signo}${}", dinero::monto(centavos.abs())).into()
}

/// Lo que da `formatDateTime` en Monali: «26 nov 2026, 12:00 p.m.».
pub fn fecha_y_hora(t: &Textos<'_>, segundos: i64, zona: &TimeZone) -> String {
    let dia = local(segundos, zona).date();
    let minuto = lugar(segundos, zona).1;
    let de_dos = format!("{:02}", minuto % 60).into();
    t.invoke_instante(dia.day().into(), dia.month().into(), dia.year().into(), minuto / 60, de_dos).into()
}

/// Los datos que espera la plantilla de Monali: los mismos que arma `construirRecibo` en `frontend/src/pdf/datos.ts`.
pub fn datos_recibo(t: &Textos<'_>, yo: &Perfil, r: &Recibo, ahora: i64) -> Value {
    let s = |v: SharedString| v.to_string();
    let zona = yo.zona();
    let de = |lista: ModelRc<SharedString>, i: usize| s(lista.row_data(i).unwrap_or_default());
    let filas = [
        (t.get_recibo_numero(), r.pago.numero.to_string()),
        (t.get_recibo_concepto(), r.concepto.clone()),
        (t.get_recibo_cita(), fecha_y_hora(t, r.inicio, &zona)),
        (t.get_recibo_tipo(), de(t.get_tipos_pago(), r.pago.tipo as usize)),
        (t.get_recibo_metodo(), de(t.get_metodos(), r.pago.metodo as usize)),
        (t.get_recibo_pagado(), fecha_y_hora(t, r.pago.pagado, &zona)),
        // Sin comas, como en Monali.
        (t.get_recibo_monto(), format!("{} MXN", dinero::monto(r.pago.monto).replace(',', ""))),
    ];
    let anulado = if r.pago.anulado.is_some() { s(t.get_recibo_anulado()) } else { String::new() };
    json!({
        "tipo": "recibo",
        "idioma": s(t.get_idioma()),
        "titulo": s(t.get_recibo_titulo()),
        "generado": s(t.invoke_generado(fecha_y_hora(t, ahora, &zona).into())),
        "organizacion": yo.consultorio,
        "profesionista": { "nombre": yo.nombre, "cedula": yo.cedula },
        "textos": {
            "leyenda": s(t.get_pdf_leyenda()), "pagina": s(t.get_pdf_pagina()), "de": s(t.get_pdf_de()),
            "cedula": s(t.get_recibo_cedula()), "fiscal": s(t.get_recibo_fiscal()), "anulado": anulado,
            "hash": "", "anexos": "", "notas": "", "fecha": "", "plantilla": "", "firma": "",
        },
        "pacientes": [{
            "nombre": r.paciente,
            "filas": filas.map(|(etiqueta, valor)| json!([s(etiqueta), valor])),
        }],
        "secciones": [],
        "notas": [],
        "indice": [],
    })
}

impl Sesion {
    /// La cuenta de la cita abierta y sus pagos.
    pub fn mostrar_cuenta(&self, datos: &Datos<'_>, cita: &str) -> Resultado<()> {
        let cuenta = self.boveda.cuenta(cita)?;
        let zona = self.boveda.perfil()?.zona();
        datos.set_cuenta(CuentaAbierta {
            precio: pesos(cuenta.precio),
            pagado: pesos(cuenta.pagado),
            saldo: pesos(cuenta.saldo()),
        });
        let filas = cuenta.pagos.iter().map(|p| Fila {
            uid: (&p.uid).into(),
            nombre: (p.tipo as usize * Metodo::TODOS.len() + p.metodo as usize).to_string().into(),
            detalle: format!("{} · {}", pesos(p.monto), escribir_fecha(local(p.pagado, &zona).date())).into(),
            numero: p.numero as i32,
            alerta: p.anulado.is_some(),
        });
        datos.set_pagos(modelo(filas.collect()));
        Ok(())
    }

    fn abrir_pago(&self, datos: &Datos<'_>, uid: &str) -> Resultado<()> {
        datos.set_pago(datos.get_pagos().iter().find(|p| p.uid == uid).ok_or(Error::NoEsta)?);
        poner_vista(datos, VistaAgenda::Pago);
        Ok(())
    }
}

impl App {
    pub fn ver_pagos(&self) {
        self.con(|datos, s| {
            s.mostrar_cuenta(datos, &datos.get_cita().uid)?;
            datos.set_pago(Fila::default());
            datos.set_forma_pago(FormaPago::default());
            poner_vista(datos, VistaAgenda::Pagos);
            Ok(())
        });
    }

    pub fn ver_pago(&self, uid: &str) {
        if self.puede_salir(Salida::Pago(uid.into())) {
            self.con(|datos, s| s.abrir_pago(datos, uid));
        }
    }

    fn cobrar(&self) {
        let bien = self.con(|datos, s| {
            datos.set_aviso("".into());
            let f = datos.get_forma_pago();
            let monto = dinero::centavos(&f.monto).ok_or(Error::Dato("monto"))?;
            let tipo = Tipo::TODOS.get(f.tipo as usize).ok_or(Error::NoEsta)?;
            let metodo = Metodo::TODOS.get(f.metodo as usize).ok_or(Error::NoEsta)?;
            s.boveda.cobrar(&datos.get_cita().uid, monto, *tipo, *metodo).map(drop)
        });
        if bien {
            self.ver_pagos();
            self.avisar("pago");
        }
    }

    fn anular_pago(&self) {
        let bien = self.con(|datos, s| {
            datos.set_confirmar(Confirmar::Nada);
            datos.set_aviso("".into());
            let uid = datos.get_pago().uid;
            s.boveda.anular_pago(&uid)?;
            s.mostrar_cuenta(datos, &datos.get_cita().uid)?;
            s.abrir_pago(datos, &uid)
        });
        if bien {
            self.avisar("anulado");
        }
    }

    /// El recibo del pago abierto, y cómo se llama su archivo.
    pub fn pdf_del_recibo(&self) -> Option<(Vec<u8>, SharedString)> {
        let mut listo = None;
        self.con_textos(|t, datos, s| {
            let recibo = s.boveda.recibo(&datos.get_pago().uid)?;
            let datos = datos_recibo(t, &s.boveda.perfil()?, &recibo, jiff::Timestamp::now().as_second());
            let bytes = pdf::crear(pdf::Plantilla::Recibo, &datos)?;
            listo = Some((bytes, t.invoke_recibo_archivo(recibo.pago.numero as i32)));
            Ok(())
        });
        listo
    }

    fn guardar_recibo(&self) {
        let Some((bytes, nombre)) = self.pdf_del_recibo() else { return };
        if let Some(ruta) = self.elegir_pdf(&nombre) {
            self.con(|_, _| Ok(std::fs::write(ruta, bytes)?));
        }
    }
}

impl Sesion {
    /// Lo de un periodo, con su último día incluido. Se queda con él solo si es válido.
    fn mostrar_periodo(&mut self, datos: &Datos<'_>, desde: Date, hasta: Date) -> Resultado<()> {
        // El núcleo cuenta hasta el día anterior al que se le da, como Monali.
        let fin = hasta.checked_add(1.day()).map_err(|_| Error::Dato("fecha"))?;
        let r = self.boveda.finanzas(desde, fin)?;
        self.gastos = self.boveda.gastos(desde, fin)?;
        self.periodo = (desde, hasta);
        let (desde, hasta): (SharedString, SharedString) =
            (escribir_fecha(desde).into(), escribir_fecha(hasta).into());
        datos.set_finanzas_desde(desde.clone());
        datos.set_finanzas_hasta(hasta.clone());
        datos.set_resumen(ResumenVisto {
            desde,
            hasta,
            cobrado: pesos(r.cobrado),
            pendiente: pesos(r.pendiente),
            gastos: pesos(r.gastos),
            utilidad: pesos(r.utilidad()),
        });
        let filas = self.gastos.iter().map(|g| Fila {
            uid: (&g.uid).into(),
            nombre: (&g.concepto).into(),
            detalle: {
                let hasta = g.hasta.map(|h| format!(" – {}", escribir_fecha(h))).unwrap_or_default();
                format!("{} · {}{hasta}", pesos(g.monto), escribir_fecha(g.fecha)).into()
            },
            numero: g.categoria as i32 + 8 * i32::from(g.mensual),
            alerta: false,
        });
        datos.set_gastos(modelo(filas.collect()));
        datos.set_forma_gasto(FormaGasto::default());
        datos.set_editando_gasto(false);
        datos.set_confirmar(Confirmar::Nada);
        datos.set_agenda_tocada(false);
        datos.set_aviso("".into());
        datos.set_pantalla(Pantalla::Finanzas);
        Ok(())
    }
}

impl App {
    /// Desde el menú; ya se preguntó por lo que hubiera sin guardar.
    pub fn entrar_a_finanzas(&self) {
        self.con(|datos, s| {
            let (desde, hasta) = s.periodo;
            s.mostrar_periodo(datos, desde, hasta)
        });
    }

    /// Vuelve de un gasto al periodo que se estaba viendo.
    pub fn ver_finanzas(&self) {
        if self.puede_salir(Salida::Finanzas) {
            self.entrar_a_finanzas();
        }
    }

    fn cambiar_periodo(&self) {
        self.con(|datos, s| {
            datos.set_aviso("".into());
            let desde = leer_fecha(&datos.get_finanzas_desde())?;
            let hasta = leer_fecha(&datos.get_finanzas_hasta())?;
            s.mostrar_periodo(datos, desde, hasta)
        });
    }

    fn mover_mes(&self, cambio: i32) {
        self.con(|datos, s| {
            let de = if cambio == 0 { hoy(&s.boveda.perfil()?.zona()) } else { s.periodo.0 };
            let mes = de.first_of_month().checked_add(i64::from(cambio).months());
            let mes = mes.map_err(|_| Error::Dato("fecha"))?;
            s.mostrar_periodo(datos, mes, mes.last_of_month())
        });
    }

    fn abrir_gasto(&self, uid: &str) {
        self.con(|datos, s| {
            // Uno nuevo es de hoy, o del primer día que se ve si hoy no está ahí.
            let hoy = hoy(&s.boveda.perfil()?.zona());
            let (desde, hasta) = s.periodo;
            let fecha = if (desde..=hasta).contains(&hoy) { hoy } else { desde };
            let nuevo = FormaGasto { fecha: escribir_fecha(fecha).into(), ..FormaGasto::default() };
            datos.set_forma_gasto(s.gastos.iter().find(|g| g.uid == uid).map_or(nuevo, |g| FormaGasto {
                uid: uid.into(),
                concepto: (&g.concepto).into(),
                categoria: g.categoria as i32,
                monto: dinero::monto(g.monto).into(),
                fecha: escribir_fecha(g.fecha).into(),
                mensual: g.mensual,
                hasta: g.hasta.map(escribir_fecha).unwrap_or_default().into(),
            }));
            datos.set_editando_gasto(true);
            datos.set_aviso("".into());
            Ok(())
        });
    }

    /// Cambia algo de los gastos y vuelve al periodo que se veía.
    fn con_el_gasto(&self, aviso: &str, f: impl FnOnce(&Sesion, FormaGasto) -> Resultado<()>) {
        let bien = self.con(|datos, s| {
            datos.set_aviso("".into());
            datos.set_confirmar(Confirmar::Nada);
            f(s, datos.get_forma_gasto())?;
            let (desde, hasta) = s.periodo;
            s.mostrar_periodo(datos, desde, hasta)
        });
        if bien {
            self.avisar(aviso);
        }
    }

    fn guardar_gasto(&self) {
        self.con_el_gasto("gasto", |s, f| {
            let hasta =
                if f.mensual && !f.hasta.trim().is_empty() { Some(leer_fecha(&f.hasta)?) } else { None };
            s.boveda
                .guardar_gasto(&Gasto {
                    uid: f.uid.into(),
                    concepto: f.concepto.into(),
                    categoria: Categoria::TODAS.get(f.categoria as usize).copied().unwrap_or_default(),
                    monto: dinero::centavos(&f.monto).ok_or(Error::Dato("monto"))?,
                    fecha: leer_fecha(&f.fecha)?,
                    mensual: f.mensual,
                    hasta,
                })
                .map(drop)
        });
    }

    fn borrar_gasto(&self) {
        self.con_el_gasto("gasto_borrado", |s, f| s.boveda.borrar_gasto(&f.uid));
    }
}

/// Quita de la ventana todo lo del dinero.
pub fn vaciar(datos: &Datos<'_>) {
    datos.set_pagos(ModelRc::default());
    datos.set_pago(Fila::default());
    datos.set_cuenta(CuentaAbierta::default());
    datos.set_forma_pago(FormaPago::default());
    datos.set_finanzas_desde("".into());
    datos.set_finanzas_hasta("".into());
    datos.set_resumen(ResumenVisto::default());
    datos.set_gastos(ModelRc::default());
    datos.set_forma_gasto(FormaGasto::default());
    datos.set_editando_gasto(false);
}

/// Conecta estas acciones con la ventana.
pub fn conectar(acciones: &Acciones<'_>, app: &Rc<App>) {
    macro_rules! al {
        ($evento:ident, |$app:ident $(, $arg:ident)*| $cuerpo:expr) => {{
            let $app = Rc::clone(app);
            acciones.$evento(move |$($arg),*| $cuerpo);
        }};
    }
    al!(on_ver_pagos, |app| app.ver_pagos());
    al!(on_ver_pago, |app, uid| app.ver_pago(&uid));
    al!(on_cobrar, |app| app.cobrar());
    al!(on_anular_pago, |app| app.anular_pago());
    al!(on_guardar_recibo, |app| app.guardar_recibo());
    al!(on_ver_finanzas, |app| app.ver_finanzas());
    al!(on_cambiar_periodo, |app| app.cambiar_periodo());
    al!(on_mover_mes, |app, cambio| app.mover_mes(cambio));
    al!(on_abrir_gasto, |app, uid| app.abrir_gasto(&uid));
    al!(on_guardar_gasto, |app| app.guardar_gasto());
    al!(on_borrar_gasto, |app| app.borrar_gasto());
}
