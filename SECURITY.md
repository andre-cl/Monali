# Política de seguridad

Monali guarda expedientes clínicos. Tomamos en serio cualquier reporte de seguridad.

## Cómo reportar una vulnerabilidad

**No abras un issue público.** Usa el reporte privado de GitHub:

1. Entra a la pestaña **Security** del repositorio.
2. Pulsa **Report a vulnerability**.
3. Describe el problema, cómo reproducirlo y su impacto. Si tienes una prueba de
   concepto, inclúyela.

Solo los mantenedores ven ese reporte. **Nunca incluyas datos reales de pacientes**;
usa datos inventados.

## Qué puedes esperar

| Paso | Plazo objetivo |
| --- | --- |
| Acuse de recibo | 3 días hábiles |
| Evaluación inicial y severidad | 10 días hábiles |
| Parche para severidad alta o crítica | 30 días naturales |

Te mantendremos al tanto del avance. Si quieres, te daremos crédito en el aviso
de seguridad cuando se publique la corrección.

## Dependencias con vulnerabilidades

`make check` y la CI corren `pip-audit`, `npm audit` y `trivy` (imagen y repositorio), y
Dependabot abre PRs cada semana. Cuando una dependencia tiene una vulnerabilidad conocida que
afecta a Monali, la actualizamos o mitigamos en estos plazos, contados desde que se publica el
aviso:

| Severidad (CVSS) | Plazo |
| --- | --- |
| Crítica | 7 días naturales |
| Alta | 30 días naturales |
| Media y baja | Con la siguiente versión |

Si no hay versión corregida, documentamos la mitigación o la excepción (con su razón y fecha de
revisión) en el PR que la agrega.

## Versiones con soporte

Monali está en beta y aún no publica versiones. Hasta la v1.0, los parches de seguridad
llegan solo a la rama `main`.

| Versión | Soporte |
| --- | --- |
| `main` | Sí |
| Commits anteriores | No |

## Alcance

Dentro del alcance: el código de este repositorio y la imagen Docker oficial.

Fuera del alcance: instalaciones modificadas por terceros, la configuración del
servidor de cada instalación (proxy, TLS, firewall) y servicios externos que cada
instalación conecte (correo, mensajería, IA).
