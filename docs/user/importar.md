# Importar datos

En *Ajustes → Importar datos* (solo admin) hay tres formas de traer información.

## Paquete Monali

Un archivo `.monali` exportado de otra instalación, con su frase. Solo entra en una organización
vacía. Las notas firmadas conservan su firma.

## Pacientes desde CSV

1. En Excel, *Guardar como → CSV*. La primera fila debe tener los nombres de las columnas.
2. Sube el archivo. Monali adivina qué columna va en cada campo; corrige lo que haga falta o elige
   «No importar» para una columna.
3. Revisa la vista previa. Las fechas pueden ir como `07/03/1990` o `1990-03-07`.
4. Si alguna fila tiene error, la pantalla dice cuál y no deja importar: corrige el archivo y súbelo
   otra vez. No se crea nadie hasta que todo esté bien.

Quien ya está registrado (mismo CURP, o mismos nombres, apellidos y fecha de nacimiento) se omite,
así que puedes volver a subir la misma lista sin duplicar pacientes.

## PDF a expedientes

Elige varios PDF a la vez. Si el nombre del archivo trae el nombre completo del paciente o su CURP
(por ejemplo `Lopez Ana - estudio 2024.pdf`), se asigna solo; si no, elígelo en la lista. Cada PDF
se cifra en tu navegador y queda en la pestaña *Adjuntos* del expediente más reciente del paciente;
si no tiene expediente, se abre uno. Ve [Adjuntos](adjuntos.md).

Todo queda en la bitácora.
