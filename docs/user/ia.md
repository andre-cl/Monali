# Inteligencia artificial

La IA de Monali llega **apagada**. Sirve para resumir un expediente, hacerle preguntas y
transcribir sesiones. Antes de enviar algo, Monali quita los datos que identifican al paciente y
te muestra lo que va a salir.

## Configurar (administración)

En *Configuración → Inteligencia artificial*:

1. Elige el **Tipo de API**: *Compatible con OpenAI* (Ollama, LM Studio, llama.cpp, vLLM, OpenAI,
   OpenRouter) o *Anthropic*.
2. Escribe la **Dirección** (por ejemplo, Ollama: `http://localhost:11434/v1`), el **Modelo** y,
   si hace falta, la **Llave de la API** (se guarda cifrada).
3. **Probar conexión** y **Guardar**. Marca **Activa** para encenderla.

Recomendamos un **modelo local** en tu red: así el texto nunca sale de tu consultorio. Si el
proveedor está fuera de tu red, Monali lo advierte.

En el modo de cifrado de extremo a extremo, tu navegador enmascara el texto. Si la IA está en tu
red y se autorizó su origen, el navegador la llama directo; si no, el texto enmascarado pasa por
el servidor y Monali te pide aceptarlo cada vez
([Instalar Monali](instalacion.md#ia-local-en-modo-de-extremo-a-extremo)).

## Usarla en un expediente

Pestaña **IA** del expediente:

- **Resumen breve**, **Resumen del historial** y **Temas recurrentes**.
- **Pregunta**: escribe una pregunta sobre el expediente y pulsa **Preguntar**.

Antes de enviar aparece **Revisa lo que se enviará**: así llegará el texto a la IA, con nombres,
fechas, teléfonos y demás datos reemplazados. Si ves algo que identifique al paciente,
**Cancelar**.

La respuesta dice «Generado por IA, verifica» y **no se guarda**: si te sirve, **Copiar** y
pégala donde haga falta. La IA no sustituye tu juicio clínico.

Pide al paciente el consentimiento de **Uso de IA** antes de usarla con su expediente
([Consentimientos](consentimientos.md)).

## Transcribir una sesión

Se configura aparte, en la misma sección: **Dirección del servicio de transcripción** (compatible
con `/v1/audio/transcriptions`; recomendado en tu red: whisper.cpp o faster-whisper), modelo y
llave.

En la pestaña **IA** del expediente, **Transcribir una sesión**:

1. **Grabar** o **Subir audio**.
2. **Enviar a transcribir**. Puede tardar unos minutos.
3. Elige la **Plantilla del borrador** y **Resumir en un borrador** o **Borrador solo con la
   transcripción**. Revisa el borrador antes de firmarlo.

El audio solo vive en la memoria de tu navegador y se descarta al transcribir, salvo que
enciendas **Guardar el audio con la nota (cifrado)**: entonces queda como adjunto del borrador.

Pide el consentimiento de **Grabación de sesión** antes de grabar.

## Quién puede

| Acción | Admin | Terapeuta | Supervisión | Recepción y auditoría |
| --- | --- | --- | --- | --- |
| Configurar | Sí | No | No | No |
| Usar en un expediente | Sí | Sí | Sí | No |
