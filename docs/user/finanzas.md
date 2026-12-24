# Finanzas y panel

## Finanzas

**Finanzas** muestra el mes: **Cobrado**, **Pendiente de cobro**, **Gastos** y **Utilidad**.
Cambia de mes con **Mes anterior** y **Mes siguiente**.

- *Cobrado* suma los [pagos](pagos.md) registrados en las citas, sin los anulados.
- *Pendiente de cobro* es lo que falta pagar de las citas atendidas.

Cada terapeuta ve solo lo suyo. Administración ve todo el consultorio y, con varias personas, el
desglose por terapeuta. Auditoría consulta sin cambiar nada.

### Gastos

**Nuevo gasto**: fecha, concepto, categoría (renta, servicios, nómina, material, honorarios,
impuestos u otro) y monto. Puede ir ligado a una sala o a un terapeuta, o a *Todo el consultorio*.

Marca **Se repite cada mes** para la renta o los servicios; con **Hasta** pones la fecha final.

**Editar** y **Borrar** están en cada renglón. Borrar no se puede deshacer.

Monali no emite facturas ni comprobantes fiscales.

## Subpaneles del mes

Los indicadores del mes viven en [Inicio](inicio.md) como subpaneles; desde **Editar inicio**
eliges cuáles ves, dónde y de qué tamaño.

| Grupo | Tarjetas |
| --- | --- |
| Dinero | Cobrado, Pendiente de cobro, Gastos, Utilidad, Cobrado y gastos por mes, Cobrado por terapeuta |
| Agenda | Citas completadas, No asistió, Ocupación de salas |
| Pacientes | Pacientes nuevos, Pacientes activos |
| Clínico | Alertas activas, Diagnósticos más frecuentes, Evolución promedio de las pruebas |

Cada tarjeta compara con el mes anterior. Las gráficas tienen debajo una tabla con los mismos
datos y **Descargar CSV**.

Las tarjetas clínicas se calculan **en tu navegador**, solo con los expedientes de los que
tienes llave: el servidor no ve los diagnósticos ni las alertas.
