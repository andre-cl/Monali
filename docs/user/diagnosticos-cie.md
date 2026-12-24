# Diagnósticos CIE

En la sección *Diagnósticos* del expediente buscas por clave o por nombre y eliges el catálogo:
**CIE-11** o **CIE-10**.

## CIE-11: viene incluida

Monali trae la CIE-11 en español tal como la publica la Organización Mundial de la Salud (versión
2026-01): unas 17,900 claves. No tienes que hacer nada.

- No trae los códigos de extensión (capítulo X), que no son diagnósticos, ni las claves sin
  título en español.
- Su licencia es [CC BY-ND 3.0 IGO](https://creativecommons.org/licenses/by-nd/3.0/igo/): se
  puede usar en cualquier consultorio, también de paga, siempre que se cite a la OMS y no se
  modifique. Por eso el buscador muestra la cita y cada diagnóstico guarda su clave, título y URI.
- Para cargar una versión más nueva sin esperar a Monali, descarga de la OMS la «Simple
  Tabulation» en español (`SimpleTabulation-ICD-11-MMS-es.zip`) y, en el servidor:

  ```bash
  docker compose cp SimpleTabulation-ICD-11-MMS-es.zip monali:/tmp/cie11.zip
  docker compose exec monali python manage.py monali_importar_cie /tmp/cie11.zip --edicion cie11 --formato oms
  ```

## CIE-10: la importa cada consultorio

La CIE-10 no viene incluida porque la OMS da permiso para redistribuirla caso por caso. Si la
necesitas (por ejemplo, para los reportes de la Secretaría de Salud), quien administra Monali la
carga una vez:

1. Descarga el catálogo de diagnósticos CIE-10 de la Dirección General de Información en Salud
   (DGIS), en Excel.
2. Ábrelo en Excel o LibreOffice y deja solo dos columnas, con estos nombres en la primera fila:
   `clave` (la clave del diagnóstico) y `descripcion` (su nombre).
3. *Guardar como → CSV UTF-8*.
4. En el servidor:

   ```bash
   docker compose cp cie10.csv monali:/tmp/cie10.csv
   docker compose exec monali python manage.py monali_importar_cie /tmp/cie10.csv --edicion cie10
   ```

Si alguna fila tiene un error (clave vacía o repetida), el comando dice en qué línea y no importa
nada. Importar de nuevo reemplaza toda la CIE-10.

Mientras no la importes, al elegir CIE-10 el buscador avisa que falta.

## Los diagnósticos ya guardados

Un diagnóstico se guarda cifrado en el expediente con su clave y su nombre. Cambiar o volver a
importar el catálogo no cambia lo que ya está escrito.

Esto no es asesoría legal.
