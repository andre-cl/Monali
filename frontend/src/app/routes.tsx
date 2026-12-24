import { Navigate, type RouteObject } from 'react-router'

import { Home } from './pages/Home'
import { NotFound } from './pages/NotFound'
import { SignIn } from '../auth/SignIn'
import { Shell } from './Shell'

// Fase 15b: cada página se descarga al abrirla (el bundle único pesaba 2.5 MB). Lo que se ve
// al entrar (Shell, Inicio, entrar) sigue en el paquete principal.
export const routes: RouteObject[] = [
  { path: '/entrar', element: <SignIn /> },
  { path: '/bienvenida', lazy: () => import('../auth/Setup').then((m) => ({ Component: m.Setup })) },
  { path: '/invitacion/:token', lazy: () => import('../auth/AcceptInvitation').then((m) => ({ Component: m.AcceptInvitation })) },
  { path: '/recuperar', lazy: () => import('../auth/Recover').then((m) => ({ Component: m.Recover })) },
  { path: '/acerca', lazy: () => import('./pages/About').then((m) => ({ Component: m.About })) },
  { path: '/p/:token', lazy: () => import('../assessments/RemotePage').then((m) => ({ Component: m.RemotePage })) },
  { path: '/c/:token', lazy: () => import('../records/pages/RemoteConsentPage').then((m) => ({ Component: m.RemoteConsentPage })) },
  { path: '/r/:slug', lazy: () => import('../agenda/BookingPage').then((m) => ({ Component: m.BookingPage })) },
  { path: '/r/:slug/cita', lazy: () => import('../agenda/MyBookingPage').then((m) => ({ Component: m.MyBookingPage })) },
  {
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: 'pacientes', lazy: () => import('../patients/Patients').then((m) => ({ Component: m.Patients })) },
      { path: 'pacientes/:id', lazy: () => import('../patients/PatientDetail').then((m) => ({ Component: m.PatientDetail })) },
      { path: 'compartidos', lazy: () => import('../records/pages/SharedCases').then((m) => ({ Component: m.SharedCases })) },
      { path: 'expedientes/:uid', lazy: () => import('../records/pages/RecordPage').then((m) => ({ Component: m.RecordPage })) },
      { path: 'expedientes/:uid/notas/:nota', lazy: () => import('../notes/NoteEditor').then((m) => ({ Component: m.NoteEditor })) },
      { path: 'expedientes/:uid/pruebas/aplicar', lazy: () => import('../assessments/ApplyPage').then((m) => ({ Component: m.ApplyPage })) },
      { path: 'agenda', lazy: () => import('../agenda/Agenda').then((m) => ({ Component: m.Agenda })) },
      { path: 'plantillas', lazy: () => import('../templates/Templates').then((m) => ({ Component: m.Templates })) },
      { path: 'plantillas/:id', lazy: () => import('../templates/TemplateEditor').then((m) => ({ Component: m.TemplateEditor })) },
      { path: 'pruebas/:id', lazy: () => import('../assessments/Builder').then((m) => ({ Component: m.AssessmentBuilder })) },
      { path: 'bitacora', lazy: () => import('../org/AuditLog').then((m) => ({ Component: m.AuditLog })) },
      { path: 'estadisticas', lazy: () => import('../dashboard/Estadisticas').then((m) => ({ Component: m.Estadisticas })) },
      // Finanzas ahora es parte de Estadísticas.
      { path: 'finanzas', element: <Navigate to="/estadisticas" replace /> },
      { path: 'inicio/editar', lazy: () => import('../dashboard/EditarInicio').then((m) => ({ Component: m.EditarInicio })) },
      // El panel ahora es Inicio: los marcadores viejos llegan ahí.
      { path: 'panel', element: <Navigate to="/" replace /> },
      { path: '*', element: <NotFound /> },
    ],
  },
]
