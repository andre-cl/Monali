# Cómo contribuir a Monali

¡Gracias por tu interés! Monali es un expediente clínico, así que la seguridad y la
privacidad van antes que la velocidad. Lee esta guía antes de abrir un pull request.

## Reglas que no se negocian

- **Nunca uses datos reales de pacientes**, ni en código, pruebas, issues o capturas.
  Solo datos sintéticos (Faker `es_MX`).
- **Pruebas primero**: escribe la prueba que falla y después el código.
- **Nada de criptografía propia**: solo libsodium (PyNaCl / libsodium-wrappers).
- **Sin peticiones a internet en tiempo de ejecución** (CDN, fuentes, telemetría).
  Las pruebas bloquean la red con `pytest-socket`.
- Todo texto visible pasa por traducciones (gettext / i18n).

## Preparar tu entorno

Necesitas [uv](https://docs.astral.sh/uv/), Node 24+ y Docker. Para Monali Lite (`lite/`),
también [Rust](https://rustup.rs/) y [cargo-deny](https://embarkstudios.github.io/cargo-deny/).

```bash
make install   # dependencias + ganchos de pre-commit
make dev       # Django en :8000 y Vite en :5173
make test      # pruebas rápidas (SQLite + vitest)
make check     # puerta de calidad completa; debe pasar antes de cada PR
```

## Flujo de trabajo

1. Crea una rama desde `main`: `git switch -c fix/descripcion`.
2. Escribe las pruebas, luego el código.
3. Corre `make check`.
4. Abre un pull request explicando el qué y el porqué.
5. CI debe estar en verde antes del *merge*.

## Firma de origen (DCO)

Cada commit debe llevar la línea `Signed-off-by`, que certifica el
[Developer Certificate of Origin 1.1](https://developercertificate.org/):
declaras que escribiste el cambio o que tienes derecho a enviarlo bajo la licencia
del proyecto (AGPL-3.0).

```bash
git commit -s -m "Mensaje del commit"
# agrega: Signed-off-by: Tu Nombre <tu@correo>
```

¿Olvidaste firmar? Corrige el último commit con `git commit --amend -s --no-edit`,
o varios con `git rebase --signoff main`.

Texto del DCO 1.1:

```text
Developer Certificate of Origin
Version 1.1

Copyright (C) 2004, 2006 The Linux Foundation and its contributors.

Everyone is permitted to copy and distribute verbatim copies of this
license document, but changing it is not allowed.


Developer's Certificate of Origin 1.1

By making a contribution to this project, I certify that:

(a) The contribution was created in whole or in part by me and I
    have the right to submit it under the open source license
    indicated in the file; or

(b) The contribution is based upon previous work that, to the best
    of my knowledge, is covered under an appropriate open source
    license and I have the right under that license to submit that
    work with modifications, whether created in whole or in part
    by me, under the same open source license (unless I am
    permitted to submit under a different license), as indicated
    in the file; or

(c) The contribution was provided directly to me by some other
    person who certified (a), (b) or (c) and I have not modified
    it.

(d) I understand and agree that this project and the contribution
    are public and that a record of the contribution (including all
    personal information I submit with it, including my sign-off) is
    maintained indefinitely and may be redistributed consistent with
    this project or the open source license(s) involved.
```

## Licencia de tus contribuciones

Al contribuir aceptas que tu código se publique bajo la AGPL-3.0 con los términos
adicionales de [`NOTICE`](NOTICE).

## Conducta y seguridad

- Sigue el [Código de Conducta](CODE_OF_CONDUCT.md).
- Las vulnerabilidades se reportan en privado: lee [`SECURITY.md`](SECURITY.md).
