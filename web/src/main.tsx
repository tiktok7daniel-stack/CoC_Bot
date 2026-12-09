import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

// Restore appearance before the first React render.
document.documentElement.dataset.deckLayout = localStorage.getItem('cf-deck-layout') === '1' ? '1' : '2'
document.documentElement.classList.toggle('large-text', localStorage.getItem('cf-text-size') === 'large')

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
