import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { captureEdgeOneAuth } from './api'
import './index.css'
import App from './App.tsx'

captureEdgeOneAuth()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
