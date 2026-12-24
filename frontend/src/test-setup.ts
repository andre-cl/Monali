import { act } from '@testing-library/react'
import { afterEach } from 'vitest'

import { limpiarAvisos } from './ui/avisos'

// La cola de avisos es global: lo que dejó una prueba no debe verse en la siguiente.
afterEach(() => act(() => limpiarAvisos()))
