import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'

const params = new URLSearchParams(location.search)
const teacher = location.pathname.replace(/\/$/, '') === '/teacher' || params.get('teacher') === '1'
const Screen = teacher ? (await import('./components/TeacherWorkbench')).default : App

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Screen />
  </StrictMode>,
)
