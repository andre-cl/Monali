/**
 * Deja que el navegador pinte el mensaje de "abriendo llaves" antes de que Argon2id lo bloquee.
 * shortcut: Argon2id corre en el hilo principal (~1 s con 64 MiB); con equipos lentos, moverlo a un Web Worker.
 */
export const afterPaint = () => new Promise((resolve) => setTimeout(resolve, 40))
