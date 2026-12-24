import { Navigate } from 'react-router'

import { Inicio } from '../../dashboard/Inicio'
import { homeFor } from '../nav'
import { useMe } from '../session'

/** "/" lleva a cada quien a su inicio (el supervisor empieza en Casos compartidos). */
export function Home() {
  const me = useMe()
  const home = me.data?.rol ? homeFor(me.data.rol) : '/'
  return home === '/' ? <Inicio /> : <Navigate to={home} replace />
}
